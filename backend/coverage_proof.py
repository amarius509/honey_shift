"""HoneyShare backend - „Detecție dovedită” (Coverage proof): GET /api/health/coverage.

Răspunde la întrebarea: „ce parte din lanțul de detecție am DEMONSTRAT recent că funcționează?”
Nu se bazează pe faptul că agentul e ONLINE, ci pe dovezi: evenimente de test HoneyHealth
(is_test=1, test_id) pe care backend-ul le-a primit și le-a confirmat (health_tests.status = 'passed'),
plus rapoartele de integritate SHA-256 și heartbeat-ul.

Modul separat de main.py (același model ca user_history.py). Doar CITEȘTE din baza de date:
nu creează evenimente, incidente sau teste. Evenimentele de test rămân separate de incidentele reale.

Scorul e determinist și explicabil: fiecare verificare obligatorie valorează la fel; procentul este
media creditelor (proven = 1, partial = fracția documentelor verificate, restul = 0).

LIMITE (spuse deschis, vezi și docs/API_CONTRACT.md secțiunea 17):
- Self-testul dovedește că MONITORUL de pe folderul capcanelor detectează deschiderea/modificarea/mutarea/
  ștergerea unui fișier dedicat de test. Nu dovedește, pentru fiecare document în parte, că orice citire
  (ex. din cache sau printr-un proces care ocolește inotify) va fi văzută.
- Integritatea (SHA-256) este dovedită PER document, de rapoartele agentului.
- Atribuirea (utilizator/IP prin auditd) nu are test dedicat: e doar „observată” și nu intră în procent.
"""
import os
from datetime import datetime, timezone

from fastapi import APIRouter, Query

# Cât timp rămâne valabilă o dovadă de detecție (implicit 24 h). Se poate schimba pentru demo:
#   export HONEYSHARE_PROOF_TTL_SECONDS=300
PROOF_TTL_SECONDS = int(os.environ.get("HONEYSHARE_PROOF_TTL_SECONDS", "86400"))
HEARTBEAT_ONLINE_SECONDS = 20   # contract: agent offline după 20 s
INTEGRITY_FRESH_SECONDS = 60    # agentul raportează la ~15 s; un raport mai vechi de 60 s nu mai dovedește nimic
TEST_TIMEOUT_SECONDS = 30       # contract: timeout test 30 s
TEST_GRACE_SECONDS = 10         # după timeout + grație, un test fără eveniment de un tip = tipul „a picat”
HISTORY_LIMIT = 10

# (id verificare, tip eveniment contract, etichetă)
DETECTION_CHECKS = [
    ("detect_opened", "FILE_OPENED", "Detectare deschidere fișier"),
    ("detect_modified", "FILE_MODIFIED", "Detectare modificare fișier"),
    ("detect_moved", "FILE_MOVED", "Detectare mutare/redenumire fișier"),
    ("detect_deleted", "FILE_DELETED", "Detectare ștergere fișier"),
]


def _parse(ts):
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None


def _age(dt, now):
    return max(0, int((now - dt).total_seconds())) if dt else None


def _pick_agent(conn, agent_id):
    if agent_id:
        return conn.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
    return conn.execute("SELECT * FROM agents ORDER BY last_heartbeat DESC LIMIT 1").fetchone()


def _check(check_id, label, status, proven_at=None, detail="", now=None, required=True, event_type=None):
    return {
        "id": check_id,
        "label": label,
        "event_type": event_type,
        "required": required,
        "status": status,  # proven | partial | stale | failed | unproven | observed
        "proven_at": _iso(proven_at),
        "age_seconds": _age(proven_at, now),
        "detail": detail,
    }


def _heartbeat_check(agent, now):
    label = "Agent online, monitor pornit (heartbeat)"
    if not agent:
        return _check("heartbeat", label, "unproven", detail="Niciun agent nu a trimis heartbeat.", now=now)
    last = _parse(agent["last_heartbeat"])
    online = last is not None and (now - last).total_seconds() <= HEARTBEAT_ONLINE_SECONDS
    if not online:
        return _check("heartbeat", label, "failed", last,
                      f"Agentul {agent['agent_id']} este OFFLINE (fără heartbeat de peste {HEARTBEAT_ONLINE_SECONDS} s).", now)
    if not agent["monitor_running"]:
        return _check("heartbeat", label, "failed", last, "Agentul e online, dar monitorul de fișiere NU rulează.", now)
    return _check("heartbeat", label, "proven", last, f"Agentul {agent['agent_id']} e online și monitorul rulează.", now)


def _detection_check(conn, agent_id, check_id, event_type, label, now, finished_test):
    """Dovada = cel mai recent eveniment de test confirmat (test 'passed') de acest tip, în TTL."""
    row = None
    if agent_id:
        row = conn.execute(
            """
            SELECT e.timestamp AS ts, t.test_id AS test_id, t.created_at AS test_created
            FROM events e JOIN health_tests t ON t.test_id = e.test_id AND t.agent_id = e.agent_id
            WHERE e.is_test = 1 AND e.agent_id = ? AND e.event_type = ? AND t.status = 'passed'
            ORDER BY e.timestamp DESC LIMIT 1
            """,
            (agent_id, event_type),
        ).fetchone()
    if row is None:
        if finished_test is not None:
            return _check(check_id, label, "failed", None,
                          f"Self-testul {finished_test['test_id'][:8]} s-a încheiat fără niciun eveniment {event_type}.",
                          now, event_type=event_type)
        return _check(check_id, label, "unproven", None, "Niciun self-test nu a demonstrat încă acest tip.",
                      now, event_type=event_type)
    proven_at = _parse(row["ts"])
    test_created = _parse(row["test_created"])
    if finished_test is not None and test_created is not None:
        later = _parse(finished_test["created_at"])
        if later is not None and later > test_created:
            return _check(check_id, label, "failed", proven_at,
                          f"Ultimul self-test ({finished_test['test_id'][:8]}) nu a produs evenimentul {event_type}.",
                          now, event_type=event_type)
    if proven_at is None or (now - proven_at).total_seconds() > PROOF_TTL_SECONDS:
        return _check(check_id, label, "stale", proven_at,
                      f"Dovada e mai veche de {PROOF_TTL_SECONDS} s: rulează un nou self-test.",
                      now, event_type=event_type)
    return _check(check_id, label, "proven", proven_at, f"Demonstrat de self-testul {row['test_id'][:8]}.",
                  now, event_type=event_type)


def _integrity_documents(conn, now, agent_id):
    """Per document: starea ultimului raport de integritate (doar documentele agentului ales, dacă există)."""
    # fara capcanele HoneyAI retrase (tabela honeyai_documents e creata de init_db)
    docs = conn.execute("SELECT * FROM documents WHERE document_id NOT IN "
                        "(SELECT document_id FROM honeyai_documents WHERE status = 'retired') "
                        "ORDER BY created_at DESC").fetchall()
    items = []
    for d in docs:
        if agent_id and d["agent_id"] != agent_id:
            continue
        rep = conn.execute(
            "SELECT * FROM health_reports WHERE document_id = ? ORDER BY id DESC LIMIT 1", (d["document_id"],)
        ).fetchone()
        last_ok = conn.execute(
            "SELECT timestamp FROM health_reports WHERE document_id = ? AND file_exists = 1 AND integrity_ok = 1 "
            "ORDER BY id DESC LIMIT 1", (d["document_id"],)
        ).fetchone()
        rep_dt = _parse(rep["timestamp"]) if rep else None
        ok_dt = _parse(last_ok["timestamp"]) if last_ok else None
        fresh = rep_dt is not None and (now - rep_dt).total_seconds() <= INTEGRITY_FRESH_SECONDS
        if rep is None:
            status = "unverified"
        elif not rep["file_exists"] or not rep["integrity_ok"]:
            status = "failed"
        elif fresh:
            status = "verified"
        else:
            status = "stale"
        items.append({
            "document_id": d["document_id"],
            "filename": d["filename"],
            "status": status,  # verified | stale | failed | unverified
            "verified_at": _iso(ok_dt),
            "verified_in_ttl": ok_dt is not None and (now - ok_dt).total_seconds() <= PROOF_TTL_SECONDS,
        })
    return items


def _integrity_check(items, now):
    label = "Integritate SHA-256 a documentelor-capcană"
    if not items:
        return _check("integrity", label, "unproven", detail="Nu există documente-capcană.", now=now), 0.0
    verified = [i for i in items if i["status"] == "verified"]
    failed = [i for i in items if i["status"] == "failed"]
    latest = max((_parse(i["verified_at"]) for i in verified if i["verified_at"]), default=None)
    fraction = len(verified) / len(items)
    if failed:
        names = ", ".join(i["document_id"] for i in failed[:5])
        return _check("integrity", label, "failed", latest,
                      f"{len(failed)} din {len(items)} documente lipsesc sau au hash diferit: {names}.", now), fraction
    if len(verified) == len(items):
        return _check("integrity", label, "proven", latest, f"{len(items)} din {len(items)} documente verificate acum.", now), 1.0
    if not verified:
        any_stale = any(i["status"] == "stale" for i in items)
        return _check("integrity", label, "stale" if any_stale else "unproven", None,
                      "Niciun document nu are un raport de integritate recent.", now), 0.0
    return _check("integrity", label, "partial", latest,
                  f"{len(verified)} din {len(items)} documente verificate acum; restul nu au raport recent.", now), fraction


def _attribution_check(conn, agent_id, now):
    label = "Atribuire utilizator/IP (auditd)"
    row = None
    if agent_id:
        row = conn.execute(
            "SELECT timestamp FROM events WHERE agent_id = ? AND source LIKE '%auditd%' AND username IS NOT NULL "
            "ORDER BY timestamp DESC LIMIT 1", (agent_id,)).fetchone()
    dt = _parse(row["timestamp"]) if row else None
    if dt is not None and (now - dt).total_seconds() <= PROOF_TTL_SECONDS:
        return _check("attribution", label, "observed", dt,
                      "Observat într-un eveniment real, nu dovedit de un self-test. Nu intră în procent.",
                      now, required=False)
    return _check("attribution", label, "unproven", None,
                  "Fără auditd, utilizatorul și IP-ul rămân null (vezi docs/AUDITD.md). Nu intră în procent.",
                  now, required=False)


def _history(conn, agent_id, now):
    if not agent_id:
        return []
    tests = conn.execute(
        "SELECT * FROM health_tests WHERE agent_id = ? ORDER BY created_at DESC LIMIT ?", (agent_id, HISTORY_LIMIT)
    ).fetchall()
    out = []
    for t in tests:
        got = {r["event_type"] for r in conn.execute(
            "SELECT DISTINCT event_type FROM events WHERE is_test = 1 AND test_id = ?", (t["test_id"],)).fetchall()}
        status = t["status"]
        created = _parse(t["created_at"])
        # un test 'pending' mai vechi decât timeout-ul va fi marcat 'failed' când agentul îl cere; îl arătăm corect
        if status == "pending" and created and (now - created).total_seconds() > TEST_TIMEOUT_SECONDS:
            status = "failed"
        out.append({
            "test_id": t["test_id"],
            "status": status,
            "created_at": t["created_at"],
            "completed_at": t["completed_at"],
            "is_test": True,
            "proven_event_types": [et for _, et, _ in DETECTION_CHECKS if et in got],
            "missing_event_types": [et for _, et, _ in DETECTION_CHECKS if et not in got],
        })
    return out


def compute(conn, now=None, agent_id=None):
    now = now or datetime.now(timezone.utc)
    agent = _pick_agent(conn, agent_id)
    aid = agent["agent_id"] if agent else agent_id

    # ultimul test „încheiat” (a trecut timeout-ul + grația): doar el poate declara un tip „picat”
    finished_test = None
    if aid:
        for t in conn.execute("SELECT * FROM health_tests WHERE agent_id = ? ORDER BY created_at DESC", (aid,)).fetchall():
            created = _parse(t["created_at"])
            if created and (now - created).total_seconds() > TEST_TIMEOUT_SECONDS + TEST_GRACE_SECONDS:
                finished_test = t
                break

    items = _integrity_documents(conn, now, aid)
    integrity, integrity_credit = _integrity_check(items, now)
    checks = [_heartbeat_check(agent, now)]
    for check_id, event_type, label in DETECTION_CHECKS:
        checks.append(_detection_check(conn, aid, check_id, event_type, label, now, finished_test))
    checks.append(integrity)
    attribution = _attribution_check(conn, aid, now)

    credit = {"proven": 1.0}
    required = [c for c in checks if c["required"]]
    total = sum(integrity_credit if c["id"] == "integrity" else credit.get(c["status"], 0.0) for c in required)
    percent = int(round(100 * total / len(required)))

    statuses = {c["status"] for c in required}
    if statuses & {"failed", "stale"}:
        status = "DEGRADED"
    elif statuses & {"unproven", "partial"}:
        status = "UNVERIFIED"
    else:
        status = "VERIFIED"

    proof_times = [_parse(c["proven_at"]) for c in required if c["status"] == "proven" and c["proven_at"]]
    detection_times = [_parse(c["proven_at"]) for c in checks if c["id"].startswith("detect_") and c["proven_at"]]
    history = _history(conn, aid, now)

    missing = [{"id": c["id"], "label": c["label"], "status": c["status"], "reason": c["detail"]}
               for c in required if c["status"] != "proven"]
    verified_24h = sum(1 for i in items if i["verified_in_ttl"])
    return {
        "agent_id": aid,
        "status": status,
        "coverage_percent": percent,
        "proof_ttl_seconds": PROOF_TTL_SECONDS,
        "last_test_at": history[0]["created_at"] if history else None,
        "last_proof_at": _iso(max(detection_times)) if detection_times else (_iso(max(proof_times)) if proof_times else None),
        "checks": checks + [attribution],
        "missing": missing,
        "documents": {
            "total": len(items),
            "verified_now": sum(1 for i in items if i["status"] == "verified"),
            "verified_in_ttl": verified_24h,
            "items": items,
        },
        "test_history": history,
        "limitations": [
            "Self-testul dovedește monitorul de pe folderul capcanelor (fișier dedicat de test), nu fiecare document în parte.",
            "inotify/watchdog nu vede orice citire; auditd ajută, dar are limite proprii (vezi docs/AUDITD.md).",
            "Integritatea SHA-256 detectează modificarea conținutului, nu citirea.",
        ],
    }


def create_router(get_db):
    router = APIRouter()

    @router.get("/api/health/coverage")
    def get_coverage(agent_id: str = Query(None)):
        conn = get_db()
        try:
            return compute(conn, agent_id=agent_id)
        finally:
            conn.close()

    return router
