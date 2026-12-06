"""HoneyShare backend - recomandare de răspuns pentru un incident (`recommendation`).

Sistemul DOAR RECOMANDĂ. Nu execută nimic (nu izolează, nu blochează conturi): decizia o ia un om.
Regulile sunt deterministe și explicabile; fiecare recomandare vine cu motivele ei.

Intrări: scorul de risc al incidentului, evenimentele reale (tip, proces, utilizator) și istoricul
utilizatorilor (în câte alte incidente apar). Acțiuni posibile:
    NONE           incidentul este rezolvat
    MONITOR        monitorizare (scor mic/mediu sau nu există motiv pentru o măsură mai dură)
    ISOLATE_HOST   izolarea stației (scor ridicat + fișiere modificate/șterse sau instrumente de transfer)
    BLOCK_ACCOUNT  blocarea temporară a unui cont (utilizator cunoscut, nu root, scor ridicat sau recidivă)

Modul separat de main.py, ca să nu se suprapună cu celelalte modificări din backend.
"""
import re

HIGH_SCORE, MEDIUM_SCORE = 70, 40
TAMPER_EVENTS = {"FILE_MODIFIED", "FILE_DELETED", "FILE_MOVED"}
# aceeași listă ca în motorul SOAR din main.py (+ rsync), potrivire pe subșir (python3, python3.11 ...)
TRANSFER_TOOLS = ["curl", "wget", "scp", "sftp", "nc", "netcat", "powershell", "python", "tar", "zip", "rsync"]
SYSTEM_ACCOUNTS = {"root"}
_IP = re.compile(r"^(\d{1,3}\.){3}\d{1,3}$|^[0-9a-fA-F:]+:[0-9a-fA-F:]*$")  # pixelul canary pune IP-ul în `username`

LABELS = {
    "NONE": "Nicio acțiune (incident rezolvat)",
    "MONITOR": "Monitorizare",
    "ISOLATE_HOST": "Izolare stație",
    "BLOCK_ACCOUNT": "Blocare cont",
}
STEPS = {
    "NONE": ["Păstrează raportul incidentului pentru evidență."],
    "MONITOR": [
        "Păstrează incidentul deschis și urmărește dacă apar evenimente noi.",
        "Confirmă cu utilizatorul sau cu administratorul dacă accesul a fost legitim.",
    ],
    "ISOLATE_HOST": [
        "După confirmarea unui om, deconectează stația de la rețea (nu o opri, ca să păstrezi dovezile).",
        "Exportă raportul incidentului și verifică procesele și conexiunile active pe stație.",
        "Reconectează stația doar după verificare.",
    ],
    "BLOCK_ACCOUNT": [
        "Contactează proprietarul contului și verifică dacă accesul a fost intenționat.",
        "Dacă nu, dezactivează temporar contul (ex. `sudo usermod -L <utilizator>` pe Linux), după aprobarea unui om.",
        "Exportă raportul incidentului și schimbă parolele/cheile contului înainte de reactivare.",
    ],
}
NOTE = "Recomandare automată bazată pe reguli. Sistemul nu execută nicio acțiune: decizia aparține unui om."


def _is_account(name):
    return bool(name) and not _IP.match(name)


def recommend(incident: dict, events: list, prior_incidents: dict) -> dict:
    """`prior_incidents`: {utilizator: număr de ALTE incidente în care apare}. Funcție pură (testabilă)."""
    score = incident.get("risk_score") or 0
    real = [e for e in events if not e.get("is_test")]
    users = sorted({e["username"] for e in real if e.get("username")})
    accounts = [u for u in users if _is_account(u)]
    external = [u for u in users if not _is_account(u)]
    processes = sorted({e["process_name"] for e in real if e.get("process_name")})
    transfer = [p for p in processes if any(t in p.lower() for t in TRANSFER_TOOLS)]
    tamper = sorted({e["event_type"] for e in real if e["event_type"] in TAMPER_EVENTS})
    repeat = [u for u in accounts if prior_incidents.get(u, 0) > 0]
    blockable = [u for u in accounts if u not in SYSTEM_ACCOUNTS]

    if incident.get("status") == "resolved":
        priority = "low"
        action, reasons = "NONE", ["Incidentul are starea „resolved”."]
        return _pack(action, priority, reasons)

    priority = "high" if score >= HIGH_SCORE else ("medium" if score >= MEDIUM_SCORE else "low")
    reasons = []
    if score >= HIGH_SCORE:
        reasons.append(f"Scor de risc {score}/100 ({HIGH_SCORE} sau mai mult: ridicat).")
    elif score >= MEDIUM_SCORE:
        reasons.append(f"Scor de risc {score}/100 (între {MEDIUM_SCORE} și {HIGH_SCORE - 1}: mediu).")
    else:
        reasons.append(f"Scor de risc {score}/100 (sub {MEDIUM_SCORE}: scăzut).")
    if tamper:
        reasons.append(f"Fișierele au fost modificate, șterse sau mutate ({', '.join(tamper)}), nu doar deschise.")
    if transfer:
        reasons.append(f"Procese asociate cu transfer sau automatizare: {', '.join(transfer)}.")
    if accounts:
        reasons.append(f"Utilizatori identificați (auditd): {', '.join(accounts)}.")
    if external:
        reasons.append(f"Acces dinspre surse externe (IP): {', '.join(external)}.")
    remote_ips = sorted({e["source_ip"] for e in real if e.get("source_ip")})
    if remote_ips:
        reasons.append(f"Conexiune remote (SSH) de la IP: {', '.join(remote_ips)}. Verifică dacă adresa aparține rețelei tale.")
    if not users:
        reasons.append("Utilizatorul este necunoscut (agentul rulează fără auditd): nu se poate recomanda blocarea unui cont.")
    for u in repeat:
        n = prior_incidents[u]
        reasons.append(f"Utilizatorul '{u}' mai apare în {n} {'alt incident' if n == 1 else 'alte incidente'}: recidivă.")

    if score >= HIGH_SCORE and (tamper or transfer):
        action = "ISOLATE_HOST"
        reasons.append("Scor ridicat împreună cu modificare de fișiere sau instrumente de transfer: stația ar putea fi compromisă.")
        if blockable:
            reasons.append(f"În plus, ia în calcul blocarea temporară a contului: {', '.join(blockable)}.")
    elif blockable and (score >= HIGH_SCORE or (score >= MEDIUM_SCORE and repeat)):
        action = "BLOCK_ACCOUNT"
        reasons.append(f"Cont cunoscut ({', '.join(blockable)}) cu activitate suspectă pe documente-capcană: blocare temporară până la verificare.")
    elif score >= HIGH_SCORE:
        action = "ISOLATE_HOST"
        reasons.append("Scor ridicat fără un cont care poate fi blocat (utilizator necunoscut, extern sau root): se recomandă izolarea stației.")
    else:
        action = "MONITOR"
        if "root" in users:
            reasons.append("Contul root nu se blochează: verifică cine a folosit `sudo` sau `su` (auth.log).")
        reasons.append("Nu există suficiente indicii pentru o măsură mai dură: se recomandă monitorizare.")
    return _pack(action, priority, reasons)


def _pack(action, priority, reasons):
    return {
        "action": action,
        "label": LABELS[action],
        "priority": priority,
        "reasons": reasons,
        "steps": STEPS[action],
        "requires_human_decision": True,
        "note": NOTE,
    }


def prior_incident_counts(conn, usernames, incident_id):
    """Pentru fiecare utilizator: în câte ALTE incidente apare cu evenimente reale."""
    counts = {}
    for user in usernames:
        counts[user] = conn.execute(
            "SELECT COUNT(DISTINCT incident_id) FROM events "
            "WHERE username = ? AND is_test = 0 AND incident_id IS NOT NULL AND incident_id != ?",
            (user, incident_id),
        ).fetchone()[0]
    return counts


def for_incident(conn, incident: dict, events: list) -> dict:
    users = sorted({e["username"] for e in events if e.get("username") and not e.get("is_test")})
    return recommend(incident, events, prior_incident_counts(conn, users, incident["incident_id"]))


def build(get_db, incident: dict, events: list) -> dict:
    conn = get_db()
    try:
        return for_incident(conn, incident, events)
    finally:
        conn.close()
