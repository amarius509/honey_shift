"""HoneyShare backend - etichete MITRE ATT&CK pentru scorul explicabil (`mitre`).

Pentru fiecare incident asociem comportamentul observat (tipul evenimentelor, procesul, sesiunea SSH,
protecția anti-flood) cu tehnici din MITRE ATT&CK (https://attack.mitre.org). Rezultatul apare în
`GET /api/incidents/{id}` sub cheia `mitre` și în raportul exportabil.

IMPORTANT - mapare ORIENTATIVĂ, nu verdict:
- regulile sunt deterministe și simple (un tabel de mai jos); nu dovedesc că un atacator a folosit
  tehnica respectivă, ci spun „comportamentul observat seamănă cu ...";
- ex. `FILE_OPENED` arată că un fișier a fost deschis, nu că s-a citit conținutul; „FILE_MODIFIED masiv"
  nu dovedește criptarea (T1486), doar seamănă cu ea;
- tactica afișată este tactica principală a tehnicii (unele tehnici apar în mai multe tactici).

`risk_factors` NU se modifică: etichetele pentru fiecare factor sunt în `mitre.factors`, aliniate după
poziție (index) cu `risk_factors`, iar `mitre.factors[i].details[j]` corespunde lui `risk_factors[i].details[j]`.

Modul separat de main.py (fără dependențe de FastAPI), ca să se poată testa și reutiliza în raport.
"""
import re

ATTACK_URL = "https://attack.mitre.org"

NOTE = (
    "Mapare orientativă MITRE ATT&CK, bazată pe reguli simple: arată cu ce tehnici seamănă comportamentul "
    "observat, nu dovedește că un atacator le-a folosit. Verifică întotdeauna evenimentele reale."
)

# ---------------------------------------------------------------- catalog
# id -> (nume, tactica principală, id tactică)
_TACTICS = {
    "TA0001": "Initial Access",
    "TA0002": "Execution",
    "TA0005": "Defense Evasion",
    "TA0006": "Credential Access",
    "TA0007": "Discovery",
    "TA0008": "Lateral Movement",
    "TA0009": "Collection",
    "TA0010": "Exfiltration",
    "TA0040": "Impact",
}
# ordinea tacticilor în matricea ATT&CK (pentru „lanțul de atac")
TACTIC_ORDER = ["TA0001", "TA0002", "TA0005", "TA0006", "TA0007", "TA0008", "TA0009", "TA0010", "TA0040"]

_TECHNIQUES = {
    "T1083": ("File and Directory Discovery", "TA0007"),
    "T1005": ("Data from Local System", "TA0009"),
    "T1074.001": ("Data Staged: Local Data Staging", "TA0009"),
    "T1560.001": ("Archive Collected Data: Archive via Utility", "TA0009"),
    "T1048": ("Exfiltration Over Alternative Protocol", "TA0010"),
    "T1041": ("Exfiltration Over C2 Channel", "TA0010"),
    "T1565.001": ("Data Manipulation: Stored Data Manipulation", "TA0040"),
    "T1486": ("Data Encrypted for Impact", "TA0040"),
    "T1485": ("Data Destruction", "TA0040"),
    "T1499": ("Endpoint Denial of Service", "TA0040"),
    "T1070.004": ("Indicator Removal: File Deletion", "TA0005"),
    "T1021.004": ("Remote Services: SSH", "TA0008"),
    "T1078": ("Valid Accounts", "TA0001"),
    "T1110": ("Brute Force", "TA0006"),
    "T1059.006": ("Command and Scripting Interpreter: Python", "TA0002"),
    "T1059.001": ("Command and Scripting Interpreter: PowerShell", "TA0002"),
}


def tactic_url(tactic_id: str) -> str:
    return f"{ATTACK_URL}/tactics/{tactic_id}/"


def technique_url(technique_id: str) -> str:
    return f"{ATTACK_URL}/techniques/{technique_id.replace('.', '/')}/"


def technique_ref(technique_id: str) -> dict:
    """Obiectul public al unei tehnici (fără dovezi)."""
    name, tactic_id = _TECHNIQUES[technique_id]
    return {
        "id": technique_id,
        "name": name,
        "tactic": _TACTICS[tactic_id],
        "tactic_id": tactic_id,
        "url": technique_url(technique_id),
    }


# ---------------------------------------------------------------- reguli de mapare
# tip de eveniment -> tehnici (orientativ)
EVENT_TECHNIQUES = {
    "FILE_OPENED": ["T1083", "T1005"],
    "FILE_READ": ["T1083", "T1005"],
    "FILE_MODIFIED": ["T1565.001"],
    "FILE_DELETED": ["T1485", "T1070.004"],
    "FILE_MOVED": ["T1074.001"],
}
MASS_MODIFY_THRESHOLD = 5  # atâtea FILE_MODIFIED reale în același incident seamănă cu criptarea în masă

# proces -> tehnici; potrivire pe „cuvinte" (nu pe subșir), ca `nc` să nu se potrivească în `sync`
PROCESS_RULES = [
    ({"tar", "zip", "gzip", "bzip2", "xz", "7z", "7za", "rar"}, ["T1560.001"]),
    ({"scp", "sftp", "rsync", "ftp"}, ["T1048"]),
    ({"curl", "wget", "nc", "ncat", "netcat"}, ["T1041"]),
    ({"python", "python2", "python3"}, ["T1059.006"]),
    ({"powershell", "pwsh"}, ["T1059.001"]),
]
_TOKEN_SPLIT = re.compile(r"[\s/\\:;(),]+")
_TOKEN_SUFFIX = re.compile(r"^(?P<name>[a-z]+?)[0-9.\-_]*(\.exe)?$")

FLOOD_AGENT = "BACKEND-GUARD"  # incidentul creat de protecția anti-flood din main.py
FLOOD_TECHNIQUES = ["T1110", "T1499"]
PRIVILEGED_USERS = {"root", "admin", "administrator", "system"}  # aceeași listă ca în motorul SOAR

# texte din `details` ale motorului SOAR (main.py, execute_soar_response) -> tip de eveniment
_SOAR_ACTION_HINTS = [
    ("Deschidere document", "FILE_OPENED"),
    ("Citire document", "FILE_READ"),
    ("Modificare document", "FILE_MODIFIED"),
    ("alterare", "FILE_MODIFIED"),
    ("Ștergere", "FILE_DELETED"),
    ("Mutare", "FILE_MOVED"),
    ("Copiere fișier", "FILE_MOVED"),
]
_QUOTED = re.compile(r"\('([^']*)'\)")
_EVENT_IN_TEXT = re.compile(r"\b(FILE_[A-Z]+)\b")


def process_techniques(process_name):
    """Tehnici pentru un nume de proces (ex. `tar`, `python3.11`, `curl/8.4`). Listă goală dacă nu se potrivește."""
    if not process_name:
        return []
    found = []
    for token in _TOKEN_SPLIT.split(str(process_name).lower()):
        m = _TOKEN_SUFFIX.match(token)
        base = m.group("name") if m else token
        for names, techniques in PROCESS_RULES:
            if base in names or token in names:
                found += [t for t in techniques if t not in found]
    return found


def event_techniques(event_type):
    return list(EVENT_TECHNIQUES.get((event_type or "").upper(), []))


def is_flood_incident(incident: dict) -> bool:
    return incident.get("agent_id") == FLOOD_AGENT


def _short(value, limit=60):
    text = str(value).replace("\n", " ").replace("\r", " ")
    return text if len(text) <= limit else text[: limit - 1] + "…"


# ---------------------------------------------------------------- incident
def _add(found: dict, technique_id: str, evidence: str):
    entry = found.setdefault(technique_id, [])
    if evidence not in entry:
        entry.append(evidence)


def _real_events(events):
    return [e for e in (events or []) if not e.get("is_test")]


def incident_techniques(incident: dict, events: list) -> dict:
    """{id tehnică: [dovezi]} pentru un incident (doar evenimente reale)."""
    found = {}
    real = _real_events(events)
    for e in real:
        for tid in event_techniques(e.get("event_type")):
            _add(found, tid, f"{e.get('event_type')} pe {e.get('document_id')}")
        for tid in process_techniques(e.get("process_name")):
            _add(found, tid, f"proces '{_short(e.get('process_name'))}'")
        if e.get("source_ip") and "auditd" in (e.get("source") or ""):
            _add(found, "T1021.004", f"sesiune SSH de la {e['source_ip']} (auditd)")
        if (e.get("username") or "").lower() in PRIVILEGED_USERS:
            _add(found, "T1078", f"acces cu contul privilegiat '{e['username']}'")
    modified = [e for e in real if e.get("event_type") == "FILE_MODIFIED"]
    if len(modified) >= MASS_MODIFY_THRESHOLD:
        _add(found, "T1486", f"{len(modified)} evenimente FILE_MODIFIED în același incident (prag {MASS_MODIFY_THRESHOLD})")
    if is_flood_incident(incident):
        for tid in FLOOD_TECHNIQUES:
            _add(found, tid, f"flood API blocat de BACKEND-GUARD ({incident.get('source_ip') or 'IP necunoscut'})")
    return found


def attack_chain(technique_ids) -> list:
    """Tacticile atinse, în ordinea matricei ATT&CK, cu tehnicile din fiecare."""
    by_tactic = {}
    for tid in technique_ids:
        by_tactic.setdefault(_TECHNIQUES[tid][1], []).append(tid)
    chain = []
    for tactic_id in TACTIC_ORDER:
        if tactic_id in by_tactic:
            chain.append({
                "tactic": _TACTICS[tactic_id],
                "tactic_id": tactic_id,
                "url": tactic_url(tactic_id),
                "technique_ids": sorted(by_tactic[tactic_id]),
            })
    return chain


# ---------------------------------------------------------------- factori de risc
def detail_techniques(text) -> list:
    """Tehnici pentru un rând din `details` (factor calculat de motorul SOAR)."""
    text = str(text or "")
    found = []
    for hint, event_type in _SOAR_ACTION_HINTS:
        if hint in text:
            found += [t for t in event_techniques(event_type) if t not in found]
            break
    if "Proces asociat cu automatizare" in text:
        m = _QUOTED.search(text)
        if m:
            found += [t for t in process_techniques(m.group(1)) if t not in found]
    if "privilegii ridicate" in text and "T1078" not in found:
        found.append("T1078")
    return found


def factor_techniques(factor: dict, incident: dict):
    """(tehnici ale factorului, tehnici pe fiecare rând din details) - liste de id-uri."""
    code = factor.get("code")
    details = [detail_techniques(d) for d in (factor.get("details") or [])]
    if code == "EVENT_CORRELATION":
        m = _EVENT_IN_TEXT.search(factor.get("description") or "")
        return (event_techniques(m.group(1)) if m else []), details
    if code == "SOAR_ANALYSIS":
        merged = []
        for row in details:
            merged += [t for t in row if t not in merged]
        return merged, details
    if code == "UNEXPLAINED" and is_flood_incident(incident):
        return list(FLOOD_TECHNIQUES), details
    return [], details


def build(incident: dict, events: list) -> dict:
    """Obiectul `mitre` al unui incident. `incident` trebuie să aibă deja `risk_factors` (risk_explain.attach)."""
    evidence = incident_techniques(incident, events)
    factors_out = []
    for index, factor in enumerate(incident.get("risk_factors") or []):
        own, per_detail = factor_techniques(factor, incident)
        for tid in own + [t for row in per_detail for t in row]:
            evidence.setdefault(tid, [])  # tehnica unui factor apare și în lista incidentului
        factors_out.append({
            "index": index,
            "code": factor.get("code"),
            "techniques": [technique_ref(t) for t in own],
            "details": [[technique_ref(t) for t in row] for row in per_detail],
        })
    techniques = []
    for tid in sorted(evidence, key=lambda t: (TACTIC_ORDER.index(_TECHNIQUES[t][1]), t)):
        ref = technique_ref(tid)
        ref["evidence"] = evidence[tid][:5]
        if len(evidence[tid]) > 5:
            ref["evidence"].append(f"+{len(evidence[tid]) - 5} altele")
        techniques.append(ref)
    chain = attack_chain([t["id"] for t in techniques])
    return {
        "indicative": True,
        "note": NOTE,
        "techniques": techniques,
        "attack_chain": chain,
        "chain_summary": " → ".join(c["tactic"] for c in chain),
        "factors": factors_out,
    }
