"""HoneyShare - autentificare agent prin API key (header X-API-Key).

Folosire în main.py:
    from auth import require_agent_key
    @app.post("/api/events", dependencies=[Depends(require_agent_key)])

Reguli:
- cheia secretă vine din variabila de mediu AGENT_API_KEY (fișierul .env din rădăcina proiectului);
- comparația se face cu secrets.compare_digest (timp constant);
- dacă AGENT_API_KEY NU este setată, serverul refuză cererile agentului (fail closed, HTTP 500
  cu mesaj clar), ca să nu rămână din greșeală deschis;
- cheia primită NU este scrisă niciodată în log sau în baza de date;
- fiecare cerere respinsă devine un incident "Unauthorized API access" (deduplicat per IP).
"""
import logging
import os
import secrets
import sqlite3
from datetime import datetime, timezone

from dotenv import load_dotenv
from fastapi import HTTPException, Request

log = logging.getLogger("honeyshare.auth")

_BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(_BASE_DIR, ".env"))  # nu suprascrie variabilele deja setate în shell

GUARD_AGENT_ID = "BACKEND-GUARD"  # același id folosit de protecția anti-brute-force
SUMMARY_PREFIX = "Unauthorized API access"

if not os.environ.get("AGENT_API_KEY", "").strip():
    log.error(
        "AGENT_API_KEY nu este setată: endpoint-urile agentului vor răspunde 500 până la configurare "
        "(vezi docs/API_KEY.md)."
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _db_path() -> str:
    # Aceeași regulă ca DB_PATH din main.py (HONEYSHARE_DB_PATH permite teste pe o bază separată).
    return os.environ.get("HONEYSHARE_DB_PATH") or os.path.join(_BASE_DIR, "data", "honeyshare.db")


def log_unauthorized_access(request: Request, reason: str) -> None:
    """Înregistrează o cerere respinsă ca incident. O singură linie de incident per IP cât timp
    rămâne deschis; următoarele respingeri doar cresc event_count/risk_score (fără inundare)."""
    client_ip = request.client.host if request.client else "unknown"
    ts = _now_iso()
    prefix = f"{SUMMARY_PREFIX} from {client_ip}"
    summary = f"{prefix}: {reason} on {request.method} {request.url.path}"
    try:
        conn = sqlite3.connect(_db_path(), timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            open_inc = conn.execute(
                "SELECT incident_id, event_count, risk_score FROM incidents "
                "WHERE agent_id = ? AND status = 'open' AND summary LIKE ? "
                "ORDER BY incident_id DESC LIMIT 1",
                (GUARD_AGENT_ID, prefix + "%"),
            ).fetchone()
            if open_inc:
                conn.execute(
                    "UPDATE incidents SET last_seen = ?, event_count = ?, risk_score = ? WHERE incident_id = ?",
                    (ts, open_inc["event_count"] + 1, min(95, open_inc["risk_score"] + 5), open_inc["incident_id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, "
                    "event_count, summary) VALUES (?, 70, 'high', 'open', ?, ?, 1, ?)",
                    (GUARD_AGENT_ID, ts, ts, summary),
                )
            conn.commit()
        finally:
            conn.close()
    except Exception:  # logarea nu trebuie să strice răspunsul 401
        log.exception("nu am putut înregistra incidentul de acces neautorizat")


def require_agent_key(request: Request) -> None:
    """Dependency FastAPI: cere header-ul X-API-Key egal cu AGENT_API_KEY."""
    expected = os.environ.get("AGENT_API_KEY", "").strip()
    if not expected:
        raise HTTPException(status_code=500, detail="Server misconfigured: AGENT_API_KEY is not set")

    provided = request.headers.get("x-api-key")
    if provided is None or provided == "":
        log_unauthorized_access(request, "missing X-API-Key")
        raise HTTPException(status_code=401, detail="Missing or invalid API key")

    # encode(): compare_digest ridică TypeError pe str non-ASCII
    if not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        log_unauthorized_access(request, "invalid X-API-Key")
        raise HTTPException(status_code=401, detail="Missing or invalid API key")
