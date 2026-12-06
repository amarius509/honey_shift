"""HoneyShare backend - istoricul unui utilizator (GET /api/users/{username}/history).

Modul separat de main.py, ca să nu se suprapună cu celelalte modificări din backend.
Se montează în main.py cu două linii (vezi `create_router`).

`username` vine din câmpul `username` al evenimentelor: pe Linux îl completează agentul cu
ajutorul auditd; pentru pixelul canary (/track/...) este adresa IP a clientului.
Evenimentele de test HoneyHealth (is_test=1) nu intră în istoric și nu contează în scor.
Scorul este determinist și explicabil: fiecare punct are un motiv în `score_breakdown`.
"""
from fastapi import APIRouter, HTTPException

# puncte pentru fiecare TIP de acțiune văzut cel puțin o dată
EVENT_TYPE_POINTS = {
    "FILE_OPENED": (10, "A deschis documente-capcană"),
    "FILE_READ": (15, "A citit documente-capcană"),
    "FILE_MODIFIED": (25, "A modificat documente-capcană"),
    "FILE_MOVED": (25, "A mutat documente-capcană"),
    "FILE_DELETED": (35, "A șters documente-capcană"),
}
REPEAT_POINTS, REPEAT_CAP = 2, 20       # +2 pentru fiecare eveniment după primul, maxim +20
DOCUMENT_POINTS, DOCUMENT_CAP = 10, 20  # +10 pentru fiecare document diferit după primul, maxim +20
OPEN_INCIDENT_POINTS, OPEN_INCIDENT_CAP = 10, 20  # +10 pentru fiecare incident deschis, maxim +20


def severity_for(score: int) -> str:
    return "high" if score >= 70 else ("medium" if score >= 40 else "low")


def compute_user_score(events: list, open_incidents: int) -> tuple:
    """(scor 0-100, [{code, description, points}]) calculat doar din evenimentele reale ale utilizatorului."""
    breakdown = []

    def add(code, description, points):
        if points > 0:
            breakdown.append({"code": code, "description": description, "points": points})

    for event_type in EVENT_TYPE_POINTS:
        n = sum(1 for e in events if e["event_type"] == event_type)
        if n:
            points, text = EVENT_TYPE_POINTS[event_type]
            add(event_type, f"{text} ({event_type} ×{n})", points)

    repeats = max(0, len(events) - 1)
    add("REPEATED_ACTIVITY", f"Activitate repetată: {len(events)} evenimente în total", min(REPEAT_CAP, repeats * REPEAT_POINTS))

    documents = {e["document_id"] for e in events}
    extra_docs = max(0, len(documents) - 1)
    add("MULTIPLE_DOCUMENTS", f"Documente-capcană diferite atinse: {len(documents)}", min(DOCUMENT_CAP, extra_docs * DOCUMENT_POINTS))

    add("OPEN_INCIDENTS", f"Incidente deschise asociate: {open_incidents}",
        min(OPEN_INCIDENT_CAP, open_incidents * OPEN_INCIDENT_POINTS))

    return min(100, sum(b["points"] for b in breakdown)), breakdown


def create_router(get_db) -> APIRouter:
    """`get_db` este funcția din main.py care deschide conexiunea SQLite (row_factory=sqlite3.Row)."""
    router = APIRouter()

    @router.get("/api/users/{username}/history")
    def user_history(username: str, limit: int = 100):
        limit = max(1, min(limit, 500))
        conn = get_db()
        try:
            rows = conn.execute(
                "SELECT * FROM events WHERE username = ? AND is_test = 0 ORDER BY timestamp DESC, rowid DESC",
                (username,),
            ).fetchall()
            if not rows:
                raise HTTPException(status_code=404, detail="No events found for this user")

            events = []
            for r in rows:
                item = dict(r)
                item["is_test"] = bool(item["is_test"])
                events.append(item)

            incident_ids = sorted({e["incident_id"] for e in events if e["incident_id"] is not None}, reverse=True)
            incidents = []
            if incident_ids:
                marks = ",".join("?" * len(incident_ids))
                incidents = [dict(r) for r in conn.execute(
                    f"SELECT * FROM incidents WHERE incident_id IN ({marks}) ORDER BY incident_id DESC", incident_ids
                ).fetchall()]
        finally:
            conn.close()

        score, breakdown = compute_user_score(events, sum(1 for i in incidents if i["status"] == "open"))
        timestamps = [e["timestamp"] for e in events]
        return {
            "username": username,
            "event_count": len(events),
            "incident_count": len(incidents),
            "first_seen": min(timestamps),
            "last_seen": max(timestamps),
            "documents": sorted({e["document_id"] for e in events}),
            "processes": sorted({e["process_name"] for e in events if e["process_name"]}),
            "source_ips": sorted({e["source_ip"] for e in events if e.get("source_ip")}),
            "cumulative_score": score,
            "severity": severity_for(score),
            "score_breakdown": breakdown,
            "incidents": incidents,
            "events": events[:limit],  # cele mai noi primele, ca în GET /api/events
        }

    return router
