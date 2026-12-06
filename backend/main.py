import os
import uuid
import sqlite3
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Query
from fastapi.responses import JSONResponse, Response, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import honeyai_api
import notifier
import source_ip as sip
from generators import (
    generate_canary_csv,
    generate_canary_docx,
    generate_canary_pdf,
)

app = FastAPI(title="HoneyShare Backend API", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Căi relative față de folderul proiectului honeyshare/
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DB_PATH = os.path.join(BASE_DIR, "data", "honeyshare.db")
HONEYFILES_DIR = os.path.join(BASE_DIR, "data", "honeyfiles")
FRONTEND_DIR = os.path.join(BASE_DIR, "frontend")
# URL public al backend-ului, scris in documentele docx/pdf (canary beacon). Pentru demo in retea:
# export HONEYSHARE_PUBLIC_URL=http://<IP-ul-serverului>:5000
PUBLIC_URL = os.environ.get("HONEYSHARE_PUBLIC_URL", "http://127.0.0.1:5000").rstrip("/")

ALLOWED_EVENT_TYPES = {
    "FILE_OPENED",
    "FILE_READ",
    "FILE_MODIFIED",
    "FILE_DELETED",
    "FILE_MOVED",
}

TRANSPARENT_GIF = (
    b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff"
    b"\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00"
    b"\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def get_db():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS documents (
            document_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            department TEXT NOT NULL,
            path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            document_id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            event_type TEXT NOT NULL,
            source TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            process_name TEXT,
            username TEXT,
            is_test INTEGER DEFAULT 0,
            test_id TEXT,
            incident_id INTEGER,
            source_ip TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS agents (
            agent_id TEXT PRIMARY KEY,
            hostname TEXT NOT NULL,
            monitor_running INTEGER NOT NULL,
            tracked_files INTEGER NOT NULL,
            last_heartbeat TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS health_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            document_id TEXT NOT NULL,
            file_exists INTEGER NOT NULL,
            integrity_ok INTEGER NOT NULL,
            timestamp TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS health_tests (
            test_id TEXT PRIMARY KEY,
            agent_id TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            completed_at TEXT
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            incident_id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id TEXT NOT NULL,
            risk_score INTEGER NOT NULL,
            severity TEXT NOT NULL,
            status TEXT NOT NULL,
            first_seen TEXT NOT NULL,
            last_seen TEXT NOT NULL,
            event_count INTEGER NOT NULL,
            summary TEXT NOT NULL,
            source_ip TEXT
        )
    """)

    sip.ensure_columns(conn)  # baze de date mai vechi: adauga coloanele source_ip
    conn.commit()
    conn.close()
    honeyai_api.ensure_schema(get_db)  # tabele HoneyAI (aditive)


init_db()

# Istoric utilizator: GET /api/users/{username}/history (cod separat in user_history.py)
from user_history import create_router as create_user_history_router
app.include_router(create_user_history_router(get_db))

# Detectie dovedita: GET /api/health/coverage (cod separat in coverage_proof.py, doar citeste)
from coverage_proof import create_router as create_coverage_router
app.include_router(create_coverage_router(get_db))

# HoneyAI: capcane adaptive dupa trenduri, /api/honeyai/* (cod separat in honeyai_api.py, aditiv)
honeyai_api.install_scope_middleware(app)
app.include_router(honeyai_api.create_router(get_db, lambda: HONEYFILES_DIR))


# --- Formatare erori conform Sectiunea 12 din API_CONTRACT ---
@app.exception_handler(HTTPException)
async def custom_http_exception_handler(request: Request, exc: HTTPException):
    return JSONResponse(
        status_code=exc.status_code,
        content={"status": "error", "message": str(exc.detail)},
    )


# --- Pydantic Models ---
class DocumentCreateRequest(BaseModel):
    name: str
    department: str
    file_type: str = "csv"
    agent_id: Optional[str] = "AGENT-001"
    # OPTIONALE (aditiv, HoneyAI - API_CONTRACT sectiunea 20). Fara ele, comportamentul ramane cel vechi.
    content: Optional[str] = None          # continut generat (doar csv/txt/json); trece prin validator
    modified_at: Optional[str] = None      # data de modificare afisata pe disc (realism)
    origin: Optional[str] = None           # "honeyai" pentru capcanele create de modul
    trend_id: Optional[str] = None
    trend_label: Optional[str] = None
    trend_source: Optional[str] = None
    generator: Optional[str] = None        # ex. "ollama:llama3.2:3b" sau "faker"


class SecurityEventRequest(BaseModel):
    event_id: str
    document_id: str
    agent_id: str
    event_type: str
    source: str
    timestamp: str
    process_name: Optional[str] = None
    username: Optional[str] = None
    is_test: bool = False
    test_id: Optional[str] = None
    # OPTIONAL (aditiv): IP-ul de unde s-a conectat cel care a atins fisierul (ex. sesiune SSH). null = local/necunoscut.
    source_ip: Optional[str] = None


class HeartbeatRequest(BaseModel):
    agent_id: str
    hostname: str
    monitor_running: bool
    tracked_files: int
    timestamp: str


class HealthReportRequest(BaseModel):
    agent_id: str
    document_id: str
    file_exists: bool
    integrity_ok: bool
    timestamp: str


class HealthTestRequest(BaseModel):
    agent_id: str


# Explicatia scorului de risc (risk_factors): cod separat in risk_explain.py
import risk_explain
risk_explain.ensure_schema(get_db)

# Raport de incident exportabil: GET /api/incidents/{id}/report (cod separat in incident_report.py)
from incident_report import create_router as create_incident_report_router
app.include_router(create_incident_report_router(get_db))

# Recomandare de raspuns (doar recomanda, nu executa nimic): cod separat in recommendation.py
import recommendation

# Etichete MITRE ATT&CK pentru scorul explicabil (aditiv, doar in detaliul incidentului): cod separat in mitre_attack.py
import mitre_attack


# ==========================================
# 1. PING
# ==========================================
@app.get("/api/ping")
def ping():
    return {"status": "online", "message": "HoneyShare API is running"}


# ==========================================
# 2 & 3. DOCUMENTS (HONEYFILES)
# ==========================================
@app.post("/api/documents", status_code=201)
def create_document(payload: DocumentCreateRequest, request: Request):
    ext = payload.file_type.lower().lstrip(".")
    is_honeyai = payload.origin == "honeyai" or getattr(request.state, "honeyai_key", False)
    if is_honeyai and payload.content is None:
        raise HTTPException(status_code=400, detail="Capcanele HoneyAI trebuie sa aiba 'content'.")
    if is_honeyai and not honeyai_api.key_ok(request):
        raise HTTPException(status_code=401, detail="Crearea capcanelor HoneyAI cere cheia HoneyAI.")
    if payload.content is not None:
        if ext not in {"csv"} | honeyai_api.EXTRA_TYPES:
            raise HTTPException(status_code=400, detail="Cu 'content' file_type poate fi csv, txt sau json.")
        honeyai_api.check_custom_content(payload.content, ext)
    elif ext not in {"csv", "docx", "pdf"}:
        raise HTTPException(status_code=400, detail="Unsupported file_type. Use csv, docx, or pdf.")

    safe_base = "".join(c for c in payload.name if c.isalnum() or c in ("_", "-")).strip()
    if not safe_base:
        raise HTTPException(status_code=400, detail="Invalid document name.")

    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] + 1
    doc_id = f"HS-{count:03d}"

    filename = f"{safe_base}.{ext}"
    rel_path = f"data/honeyfiles/{filename}"
    abs_path = os.path.join(HONEYFILES_DIR, filename)

    # Dacă există deja un fișier cu același nume, adăugăm sufixul doc_id
    if os.path.exists(abs_path):
        filename = f"{safe_base}_{doc_id}.{ext}"
        rel_path = f"data/honeyfiles/{filename}"
        abs_path = os.path.join(HONEYFILES_DIR, filename)

    tracking_url = f"{PUBLIC_URL}/track/{doc_id}"

    if payload.content is not None:
        sha256 = honeyai_api.write_custom_file(abs_path, payload.content, payload.modified_at)
    elif ext == "csv":
        sha256 = generate_canary_csv(abs_path, doc_id, payload.department)
    elif ext == "docx":
        sha256 = generate_canary_docx(abs_path, doc_id, payload.department, tracking_url)
    else:
        sha256 = generate_canary_pdf(abs_path, doc_id, payload.department, tracking_url)

    created_at = utc_now_iso()
    agent_id = payload.agent_id or "AGENT-001"

    conn.execute(
        """
        INSERT INTO documents (document_id, filename, department, path, sha256, agent_id, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (doc_id, filename, payload.department, rel_path, sha256, agent_id, created_at),
    )
    if is_honeyai:
        honeyai_api.register_document(conn, doc_id, payload)
    conn.commit()
    conn.close()

    result = {
        "document_id": doc_id,
        "filename": filename,
        "department": payload.department,
        "path": rel_path,
        "sha256": sha256,
        "agent_id": agent_id,
        "created_at": created_at,
    }
    if is_honeyai:  # campuri aditive, doar pentru capcanele HoneyAI
        result.update(origin="honeyai", trend_id=payload.trend_id, trend_label=payload.trend_label,
                      trend_source=payload.trend_source, generator=payload.generator)
    return result


@app.get("/api/documents")
def list_documents():
    conn = get_db()
    docs = honeyai_api.list_documents_enriched(conn)  # fara capcanele HoneyAI retrase; +origin/trend_*
    conn.close()
    return docs


# ==========================================
# 4 & 5. SECURITY EVENTS + INCIDENT CORRELATION
# ==========================================
def process_security_event(conn: sqlite3.Connection, ev: dict):
    # Deduplicare: repeated event IDs must not create duplicate events
    existing = conn.execute("SELECT event_id FROM events WHERE event_id = ?", (ev["event_id"],)).fetchone()
    if existing:
        return {"status": "duplicate_ignored", "event_id": ev["event_id"]}

    incident_id = None

    # Dacă este eveniment de test HoneyHealth -> NU creează incident, dar confirmă testul!
    if ev["is_test"]:
        if ev.get("test_id"):
            test_row = conn.execute(
                "SELECT * FROM health_tests WHERE test_id = ?", (ev["test_id"],)
            ).fetchone()
            if test_row and test_row["status"] == "pending":
                elapsed = (datetime.now(timezone.utc) - parse_iso(test_row["created_at"])).total_seconds()
                new_status = "passed" if elapsed <= 30 else "failed"
                conn.execute(
                    "UPDATE health_tests SET status = ?, completed_at = ? WHERE test_id = ?",
                    (new_status, utc_now_iso(), ev["test_id"]),
                )
    else:
        # Eveniment real -> Corelează într-un incident deschis pe același agent_id sau creează unul nou
        open_inc = conn.execute(
            "SELECT * FROM incidents WHERE agent_id = ? AND status = 'open' ORDER BY incident_id DESC LIMIT 1",
            (ev["agent_id"],),
        ).fetchone()

        if open_inc:
            incident_id = open_inc["incident_id"]
            new_count = open_inc["event_count"] + 1
            new_score = min(100, open_inc["risk_score"] + 15)
            severity = "high" if new_score >= 70 else ("medium" if new_score >= 40 else "low")
            conn.execute(
                """
                UPDATE incidents
                SET last_seen = ?, event_count = ?, risk_score = ?, severity = ?
                WHERE incident_id = ?
                """,
                (ev["timestamp"], new_count, new_score, severity, incident_id),
            )
        else:
            base_score = 70 if ev["event_type"] in {"FILE_READ", "FILE_MODIFIED", "FILE_DELETED"} else 50
            severity = "high" if base_score >= 70 else "medium"
            cur = conn.execute(
                """
                INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary)
                VALUES (?, ?, ?, 'open', ?, ?, 1, ?)
                """,
                (
                    ev["agent_id"],
                    base_score,
                    severity,
                    ev["timestamp"],
                    ev["timestamp"],
                    f"Unauthorized {ev['event_type']} detected on {ev['document_id']}",
                ),
            )
            incident_id = cur.lastrowid

    conn.execute(
        """
        INSERT INTO events (
            event_id, document_id, agent_id, event_type, source, timestamp,
            process_name, username, is_test, test_id, incident_id, source_ip
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ev["event_id"],
            ev["document_id"],
            ev["agent_id"],
            ev["event_type"],
            ev["source"],
            ev["timestamp"],
            ev.get("process_name"),
            ev.get("username"),
            1 if ev["is_test"] else 0,
            ev.get("test_id"),
            incident_id,
            sip.normalize_ip(ev.get("source_ip")),
        ),
    )
    conn.commit()
    return {"status": "recorded", "event_id": ev["event_id"], "incident_id": incident_id}


@app.post("/api/events", status_code=201)
def submit_event(payload: SecurityEventRequest, request: Request, background: BackgroundTasks):
    if payload.event_type not in ALLOWED_EVENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid event_type. Allowed: {sorted(ALLOWED_EVENT_TYPES)}",
        )

    conn = get_db()
    res = process_security_event(conn, payload.model_dump())
    conn.close()
    risk_explain.record_correlation(get_db, res.get("incident_id"), payload.event_type, payload.document_id)
    # Evenimentele de test HoneyHealth si duplicatele NU declanseaza SOAR
    # (contract: evenimentele de test nu creeaza incidente).
    if payload.is_test or res.get("status") == "duplicate_ignored":
        return res
    # Declanșare automată analiză și răspuns SOAR pentru fiecare eveniment real primit de la agent
    soar_report = execute_soar_response(
        document_id=getattr(payload, "document_id", "UNKNOWN"),
        event_type=getattr(payload, "event_type", "FILE_READ"),
        agent_id=getattr(payload, "agent_id", "AGENT-001"),
        # IP-ul care trimite evenimentul este al AGENTULUI (nu al atacatorului): nu il folosim pentru blocare,
        # altfel un scor mare ar bloca (429) agentul de pe alt calculator timp de 300s.
        source_ip="unknown",
        username=payload.username or "unknown",
        process_name=payload.process_name or "unknown",
        timestamp=getattr(payload, "timestamp", None),
        existing_incident_id=res.get("incident_id"),
    )
    risk_explain.record_soar(get_db, soar_report)
    # Alerta Telegram (optionala) dupa ce scorul incidentului e final; ruleaza in fundal, nu blocheaza raspunsul
    background.add_task(notifier.notify_incident, get_db, res.get("incident_id"), payload.model_dump(), PUBLIC_URL + "/")
    return res


@app.get("/api/events")
def list_events():
    conn = get_db()
    rows = conn.execute("SELECT * FROM events ORDER BY timestamp DESC").fetchall()
    conn.close()
    result = []
    for r in rows:
        item = dict(r)
        item["is_test"] = bool(item["is_test"])
        result.append(item)
    return result


# ==========================================
# BONUS: CANARY BEACON TRACKING PIXEL (DOCX/PDF)
# ==========================================
@app.get("/track/{document_id}")
def track_canary_beacon(document_id: str, request: Request, background: BackgroundTasks):
    conn = get_db()
    doc = conn.execute("SELECT * FROM documents WHERE document_id = ?", (document_id,)).fetchone()
    agent_id = doc["agent_id"] if doc else "AGENT-001"
    client_ip = request.client.host if request.client else None

    ev = {
        "event_id": f"beacon-{uuid.uuid4()}",
        "document_id": document_id,
        "agent_id": agent_id,
        "event_type": "FILE_OPENED",
        "source": "canary_beacon",
        "timestamp": utc_now_iso(),
        "process_name": request.headers.get("user-agent"),
        "username": client_ip,
        "is_test": False,
        "test_id": None,
        "source_ip": client_ip,  # normalizat/validat la salvare (ex. "testclient" nu e IP -> null)
    }
    res = process_security_event(conn, ev)
    conn.close()
    risk_explain.record_correlation(get_db, res.get("incident_id"), ev["event_type"], document_id)
    if res.get("status") != "duplicate_ignored":
        background.add_task(notifier.notify_incident, get_db, res.get("incident_id"), ev, PUBLIC_URL + "/")
    return Response(content=TRANSPARENT_GIF, media_type="image/gif")


# ==========================================
# 6 & 7. AGENTS HEARTBEAT & LIST
# ==========================================
def compute_agent_status(last_heartbeat_iso: str) -> str:
    try:
        diff = (datetime.now(timezone.utc) - parse_iso(last_heartbeat_iso)).total_seconds()
        return "ONLINE" if diff <= 20 else "OFFLINE"
    except Exception:
        return "OFFLINE"


@app.post("/api/agents/heartbeat")
def agent_heartbeat(payload: HeartbeatRequest):
    conn = get_db()
    conn.execute(
        """
        INSERT INTO agents (agent_id, hostname, monitor_running, tracked_files, last_heartbeat)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(agent_id) DO UPDATE SET
            hostname = excluded.hostname,
            monitor_running = excluded.monitor_running,
            tracked_files = excluded.tracked_files,
            last_heartbeat = excluded.last_heartbeat
        """,
        (
            payload.agent_id,
            payload.hostname,
            1 if payload.monitor_running else 0,
            payload.tracked_files,
            payload.timestamp,
        ),
    )
    conn.commit()
    conn.close()
    return {"status": "ok", "agent_id": payload.agent_id}


@app.get("/api/agents")
def list_agents():
    conn = get_db()
    rows = conn.execute("SELECT * FROM agents").fetchall()
    conn.close()
    agents = []
    for r in rows:
        item = dict(r)
        item["monitor_running"] = bool(item["monitor_running"])
        item["status"] = compute_agent_status(item["last_heartbeat"])
        agents.append(item)
    return agents


# ==========================================
# 8, 9, 10 & 11. HONEYHEALTH
# ==========================================
@app.post("/api/health/report", status_code=201)
def submit_health_report(payload: HealthReportRequest):
    conn = get_db()
    conn.execute(
        """
        INSERT INTO health_reports (agent_id, document_id, file_exists, integrity_ok, timestamp)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            payload.agent_id,
            payload.document_id,
            1 if payload.file_exists else 0,
            1 if payload.integrity_ok else 0,
            payload.timestamp,
        ),
    )
    conn.commit()
    conn.close()
    return {"status": "recorded"}


@app.get("/api/health")
def get_health_status():
    conn = get_db()
    agents = conn.execute("SELECT * FROM agents").fetchall()
    docs = conn.execute(f"SELECT * FROM documents WHERE {honeyai_api.NOT_RETIRED}").fetchall()
    last_test = conn.execute("SELECT * FROM health_tests ORDER BY created_at DESC LIMIT 1").fetchone()

    agent_status = "OFFLINE"
    monitor_running = False
    if agents:
        for a in agents:
            if compute_agent_status(a["last_heartbeat"]) == "ONLINE":
                agent_status = "ONLINE"
                monitor_running = bool(a["monitor_running"])
                break

    doc_statuses = []
    any_missing = False
    any_failed_integrity = False

    for d in docs:
        rep = conn.execute(
            "SELECT * FROM health_reports WHERE document_id = ? ORDER BY id DESC LIMIT 1",
            (d["document_id"],),
        ).fetchone()

        if not rep:
            avail = "UNKNOWN"
            integ = "UNVERIFIED"
        else:
            avail = "PRESENT" if rep["file_exists"] else "MISSING"
            integ = "PASSED" if rep["integrity_ok"] else "FAILED"
            if not rep["file_exists"]:
                any_missing = True
            if not rep["integrity_ok"]:
                any_failed_integrity = True

        doc_statuses.append({
            "document_id": d["document_id"],
            "filename": d["filename"],
            "availability": avail,
            "integrity_status": integ,
        })

    # Regula din contract: An online agent does not automatically mean that protection is verified
    test_passed = last_test is not None and last_test["status"] == "passed"
    # VERIFIED doar daca exista documente-capcana si fiecare a fost verificat de agent
    all_reported = bool(docs) and all(d["integrity_status"] != "UNVERIFIED" for d in doc_statuses)
    if (agent_status == "ONLINE" and monitor_running and test_passed and all_reported
            and not any_missing and not any_failed_integrity):
        protection_status = "VERIFIED"
    elif agent_status == "ONLINE" and (any_missing or any_failed_integrity or not monitor_running):
        protection_status = "DEGRADED"
    else:
        protection_status = "UNVERIFIED"

    conn.close()
    return {
        "protection_status": protection_status,
        "agent_status": agent_status,
        "last_test_status": last_test["status"] if last_test else "unverified",
        "documents": doc_statuses,
    }


@app.post("/api/health/test", status_code=201)
def start_health_test(payload: HealthTestRequest):
    test_id = str(uuid.uuid4())
    conn = get_db()
    conn.execute(
        "INSERT INTO health_tests (test_id, agent_id, status, created_at) VALUES (?, ?, 'pending', ?)",
        (test_id, payload.agent_id, utc_now_iso()),
    )
    conn.commit()
    conn.close()
    return {"test_id": test_id, "status": "pending"}


@app.get("/api/health/test/pending")
def get_pending_tests(agent_id: str = Query(...)):
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM health_tests WHERE agent_id = ? AND status = 'pending'",
        (agent_id,),
    ).fetchall()

    now = datetime.now(timezone.utc)
    valid_pending = []
    for r in rows:
        elapsed = (now - parse_iso(r["created_at"])).total_seconds()
        if elapsed > 30:
            conn.execute(
                "UPDATE health_tests SET status = 'failed', completed_at = ? WHERE test_id = ?",
                (utc_now_iso(), r["test_id"]),
            )
        else:
            valid_pending.append({
                "test_id": r["test_id"],
                "agent_id": r["agent_id"],
                "status": "pending",
                "created_at": r["created_at"],
            })
    conn.commit()
    conn.close()
    return valid_pending


# ==========================================
# ALERTE TELEGRAM (optional, vezi backend/notifier.py si API_CONTRACT sectiunea 18)
# ==========================================
@app.get("/api/notifications/status")
def notifications_status():
    return {"telegram_configured": notifier.is_configured()}


@app.post("/api/notifications/test")
def notifications_test():
    result = notifier.send_test_alert(PUBLIC_URL + "/")
    return {"status": result, "is_test": True}


@app.get("/api/incidents")
def list_incidents():
    conn = get_db()
    rows = conn.execute("SELECT * FROM incidents ORDER BY incident_id DESC").fetchall()
    incidents = sip.attach_to_incidents(conn, [dict(r) for r in rows])
    conn.close()
    return [risk_explain.attach(i) for i in incidents]


@app.get("/api/incidents/{incident_id}")
def get_incident_details(incident_id: int):
    conn = get_db()
    inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
    if not inc:
        conn.close()
        raise HTTPException(status_code=404, detail="Incident not found")

    ev_rows = conn.execute(
        "SELECT * FROM events WHERE incident_id = ? ORDER BY timestamp ASC",
        (incident_id,),
    ).fetchall()
    conn.close()

    events = []
    for e in ev_rows:
        item = dict(e)
        item["is_test"] = bool(item["is_test"])
        events.append(item)

    result = risk_explain.attach(dict(inc))
    result["source_ips"] = sip.ips_of(events, inc["source_ip"])
    result["events"] = events
    result["recommendation"] = recommendation.build(get_db, result, events)
    result["mitre"] = mitre_attack.build(result, events)
    return result


@app.post("/api/incidents/{incident_id}/resolve")
def resolve_incident(incident_id: int):
    conn = get_db()
    inc = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
    if not inc:
        conn.close()
        raise HTTPException(status_code=404, detail="Incident not found")

    conn.execute("UPDATE incidents SET status = 'resolved' WHERE incident_id = ?", (incident_id,))
    conn.commit()
    updated = risk_explain.attach(dict(conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()))
    conn.close()
    return updated



@app.get("/api/stats")
def get_dashboard_stats():
    conn = get_db()
    total_docs = conn.execute(f"SELECT COUNT(*) FROM documents WHERE {honeyai_api.NOT_RETIRED}").fetchone()[0]
    total_events = conn.execute("SELECT COUNT(*) FROM events WHERE is_test = 0").fetchone()[0]
    open_incidents = conn.execute("SELECT COUNT(*) FROM incidents WHERE status = 'open'").fetchone()[0]
    resolved_incidents = conn.execute("SELECT COUNT(*) FROM incidents WHERE status = 'resolved'").fetchone()[0]
    agents = conn.execute("SELECT * FROM agents").fetchall()
    online_agents = sum(1 for a in agents if compute_agent_status(a["last_heartbeat"]) == "ONLINE")
    conn.close()

    return {
        "total_documents": total_docs,
        "total_events": total_events,
        "open_incidents": open_incidents,
        "resolved_incidents": resolved_incidents,
        "online_agents": online_agents,
        "total_agents": len(agents),
    }
REQUEST_HISTORY = defaultdict(list)
BANNED_IPS = {}

RATE_LIMIT_MAX_REQUESTS = 300  # Maxim 300 cereri per minut per IP (dashboard + agent + health pe aceeasi masina)
RATE_LIMIT_WINDOW_SEC = 60     # Fereastra de timp (60 secunde)
BAN_DURATION_SEC = 30          # Cât timp rămâne blocat IP-ul atacatorului (30 secunde)


@app.middleware("http")
async def anti_bruteforce_middleware(request: Request, call_next):
    client_ip = request.client.host if request.client else "unknown"
    now = time.time()

    # Traficul local (dashboard + agent pe aceeasi masina) nu este limitat:
    # altfel polling-ul legitim blocheaza chiar si agentul si creeaza incidente false.
    if client_ip in ("127.0.0.1", "::1"):
        return await call_next(request)

    if client_ip in BANNED_IPS:
        if now < BANNED_IPS[client_ip]:
            retry_after = int(BANNED_IPS[client_ip] - now) + 1
            return JSONResponse(
                status_code=429,
                content={
                    "status": "error",
                    "message": f"Too many requests (Brute Force protection). Try again in {retry_after}s.",
                },
            )
        else:
            del BANNED_IPS[client_ip]

  
    REQUEST_HISTORY[client_ip] = [
        ts for ts in REQUEST_HISTORY[client_ip] if now - ts < RATE_LIMIT_WINDOW_SEC
    ]
    REQUEST_HISTORY[client_ip].append(now)

    
    if len(REQUEST_HISTORY[client_ip]) > RATE_LIMIT_MAX_REQUESTS:
        BANNED_IPS[client_ip] = now + BAN_DURATION_SEC
        REQUEST_HISTORY[client_ip].clear()

        
        try:
            conn = get_db()
            ts_iso = utc_now_iso()
            conn.execute(
                """
                INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary, source_ip)
                VALUES (?, 85, 'high', 'open', ?, ?, 1, ?, ?)
                """,
                (
                    "BACKEND-GUARD",
                    ts_iso,
                    ts_iso,
                    f"Brute-force / API flood detected and blocked from IP {client_ip}",
                    sip.normalize_ip(client_ip),
                ),
            )
            conn.commit()
            conn.close()
        except Exception:
            pass

        return JSONResponse(
            status_code=429,
            content={
                "status": "error",
                "message": "Rate limit exceeded. IP temporarily blocked for 30 seconds.",
            },
        )

    return await call_next(request)
# ==========================================
# SOAR RESPONSE ENGINE (LOW / MEDIUM / HIGH & CRITICAL)
# ==========================================
import os

WATCHLIST = {}
AGENT_COMMANDS = defaultdict(list)


class AccessAnalysisRequest(BaseModel):
    document_id: str
    event_type: str
    agent_id: Optional[str] = "AGENT-001"
    source_ip: Optional[str] = "unknown"
    username: Optional[str] = "unknown"
    process_name: Optional[str] = "unknown"
    timestamp: Optional[str] = None


def execute_soar_response(
    document_id: str,
    event_type: str,
    agent_id: str = "AGENT-001",
    source_ip: str = "unknown",
    username: str = "unknown",
    process_name: str = "unknown",
    timestamp: Optional[str] = None,
    existing_incident_id: Optional[int] = None,
) -> dict:
    score = 0
    factors = []
    now = time.time()
    ts_iso = utc_now_iso()

    ev = (event_type or "").upper()
    proc = (process_name or "").lower()
    user = (username or "").lower()
    actor_key = (source_ip, user)

    # 1. Evaluare acțiune (0 - 55p)
    action_weights = {
        # tipurile din API_CONTRACT (cele emise de agent)
        "FILE_OPENED": (20, "Deschidere document-capcană (posibilă recunoaștere)"),
        "FILE_MODIFIED": (45, "Modificare document-capcană"),
        "FILE_DELETED": (55, "Ștergere document-capcană (posibilă acoperire a urmelor)"),
        "FILE_MOVED": (50, "Mutare/redenumire document-capcană (posibilă exfiltrare)"),
        # denumiri mai vechi, păstrate pentru /api/risk/analyze
        "FILE_READ": (35, "Citire document-capcană (posibilă recunoaștere)"),
        "API_ACCESS": (20, "Accesare directă prin endpoint API"),
        "FILE_MODIFY": (45, "Tentativă de alterare/modificare a fișierului"),
        "FILE_COPY": (50, "Copiere fișier detectată (risc ridicat de exfiltrare)"),
        "FILE_DELETE": (55, "Ștergere fișier detectată (posibilă acoperire a urmelor)"),
    }
    pts, desc = action_weights.get(ev, (20, f"Acțiune neobișnuită detectată ({ev})"))
    score += pts
    factors.append(f"+{pts}p: {desc}")

    # 2. Evaluare proces (0 - 25p)
    exfil_tools = ["curl", "wget", "scp", "sftp", "nc", "netcat", "powershell", "python", "tar", "zip"]
    if any(tool in proc for tool in exfil_tools):
        score += 25
        factors.append(f"+25p: Proces asociat cu automatizare sau exfiltrare ('{process_name}')")
    elif proc not in ("unknown", "", "explorer.exe", "finder"):
        score += 10
        factors.append(f"+10p: Proces non-standard ('{process_name}')")

    # 3. Evaluare utilizator (0 - 15p)
    if user in ("root", "admin", "administrator", "system"):
        score += 15
        factors.append(f"+15p: Acces cu privilegii ridicate (user: '{username}')")

    # 4. Evaluare oră (0 - 15p)
    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00")) if timestamp else datetime.now(timezone.utc)
    except Exception:
        dt = datetime.now(timezone.utc)

    if dt.hour < 7 or dt.hour >= 20:
        score += 15
        factors.append(f"+15p: Accesare în afara orelor de program (ora {dt.hour:02d}:{dt.minute:02d})")
    elif dt.weekday() >= 5:
        score += 10
        factors.append("+10p: Accesare în weekend")

    # 5. Verificare Watchlist (Escaladare la recidivă în 10 min)
    if actor_key in WATCHLIST and now < WATCHLIST[actor_key]["expires_at"]:
        WATCHLIST[actor_key]["hits"] += 1
        score += 30
        factors.append("+30p: Recidivă detectată (actorul era deja sub investigație în Watchlist)")

    score = min(score, 100)
    conn = get_db()
    actions_taken = []
    incident_id = None

    if score < 35:
        # NIVEL LOW -> Passive Logging
        threat_level = "low"
        response_mode = "OBSERVE_ONLY"
        analysis_summary = "Pericol SCĂZUT: Accesare izolatǎ fără indicatori suplimentari. Lăsat în pace (doar logare pasivă)."
        actions_taken.append("Logged passively without triggering alert or containment")

    elif score < 60:
        # NIVEL MEDIUM -> Investigare & Watchlist
        threat_level = "medium"
        response_mode = "INVESTIGATE_WATCHLIST"
        analysis_summary = "Pericol MEDIU: Accesare suspectă plasată sub investigație activă și adăugată în Watchlist."

        if actor_key in WATCHLIST and now < WATCHLIST[actor_key]["expires_at"]:
            incident_id = WATCHLIST[actor_key]["incident_id"]
            conn.execute(
                "UPDATE incidents SET last_seen = ?, event_count = event_count + 1, risk_score = ? WHERE incident_id = ?",
                (ts_iso, score, incident_id),
            )
            actions_taken.append(f"Updated active investigation incident #{incident_id}")
        elif existing_incident_id:
            incident_id = existing_incident_id
            WATCHLIST[actor_key] = {"expires_at": now + 600, "hits": 1, "incident_id": incident_id}
            actions_taken.append(f"Linked to existing incident #{incident_id}; added to 10-min Watchlist")
        else:
            cur = conn.execute(
                """
                INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary)
                VALUES (?, ?, 'medium', 'open', ?, ?, 1, ?)
                """,
                (
                    agent_id,
                    score,
                    ts_iso,
                    ts_iso,
                    f"[INVESTIGATING] Suspicious access on {document_id} by {username} ({source_ip})",
                ),
            )
            incident_id = cur.lastrowid
            WATCHLIST[actor_key] = {"expires_at": now + 600, "hits": 1, "incident_id": incident_id}
            actions_taken.append(f"Created investigation incident #{incident_id}")
            actions_taken.append(f"Added ({source_ip}, {username}) to 10-min Watchlist")

    else:
        # NIVEL HIGH & CRITICAL -> Izolare & Neutralizare
        threat_level = "critical" if score >= 80 else "high"
        response_mode = "CONTAIN_AND_NEUTRALIZE"
        analysis_summary = (
            f"Pericol {threat_level.upper()}: Amenințare confirmată! "
            "Incident marcat pentru izolare; vezi recomandarea de răspuns (decizia aparține unui om)."
        )

        # 1. Izolare IP
        if source_ip not in ("unknown", "127.0.0.1", "localhost"):
            BANNED_IPS[source_ip] = now + 300
            actions_taken.append(f"ISOLATED: Blocked source IP {source_ip} for 300s across all API routes")
        else:
            actions_taken.append(f"ISOLATED: Flagged session/user '{username}' (local IP exempted)")

        # 2. Documentul-capcana NU este modificat/sters: ar strica verificarea de integritate (HoneyHealth)
        #    si ar genera evenimente noi. Incidentul si recomandarea ramân dovada; decizia e a unui om.
        actions_taken.append(f"FLAGGED: Document {document_id} marcat in incident (fisierul ramane neschimbat, pentru integritate)")

        # 3. Coadă comenzi agent
        AGENT_COMMANDS[agent_id].append({
            "command": "QUARANTINE_AND_WIPE",
            "document_id": document_id,
            "target_process": process_name,
            "issued_at": ts_iso,
        })
        actions_taken.append(f"QUEUED: Dispatched QUARANTINE_AND_WIPE command for agent {agent_id}")

        # 4. Incident: daca evenimentul are deja incident (contract), il actualizam, nu cream un al doilea
        if existing_incident_id:
            incident_id = existing_incident_id
            conn.execute(
                "UPDATE incidents SET risk_score = MAX(risk_score, ?) WHERE incident_id = ?",
                (score, incident_id),
            )
            actions_taken.append(f"Updated existing incident #{incident_id} (no duplicate created)")
            if actor_key in WATCHLIST:
                del WATCHLIST[actor_key]
            conn.commit()
            conn.close()
            return {
                "risk_score": score,
                "threat_level": threat_level,
                "response_mode": response_mode,
                "analysis": analysis_summary,
                "factors": factors,
                "actions_taken": actions_taken,
                "incident_id": incident_id,
                "evaluated_at": ts_iso,
            }
        cur = conn.execute(
            """
            INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary)
            VALUES (?, ?, ?, 'open', ?, ?, 1, ?)
            """,
            (
                agent_id,
                score,
                threat_level,
                ts_iso,
                ts_iso,
                f"[CONTAINED] {threat_level.upper()} threat on {document_id} via {ev} ({process_name}) - marcat pentru izolare",
            ),
        )
        incident_id = cur.lastrowid

        if actor_key in WATCHLIST:
            del WATCHLIST[actor_key]

    conn.commit()
    conn.close()

    return {
        "risk_score": score,
        "threat_level": threat_level,
        "response_mode": response_mode,
        "analysis": analysis_summary,
        "factors": factors,
        "actions_taken": actions_taken,
        "incident_id": incident_id,
        "evaluated_at": ts_iso,
    }


@app.post("/api/risk/analyze")
def evaluate_access_report(payload: AccessAnalysisRequest):
    report = execute_soar_response(
        document_id=payload.document_id,
        event_type=payload.event_type,
        agent_id=payload.agent_id,
        source_ip=payload.source_ip,
        username=payload.username,
        process_name=payload.process_name,
        timestamp=payload.timestamp,
    )
    risk_explain.record_soar(get_db, report)
    return {
        "document_id": payload.document_id,
        "event_type": payload.event_type,
        "source_ip": payload.source_ip,
        **report,
    }


@app.get("/api/agents/{agent_id}/commands")
def fetch_agent_commands(agent_id: str):
    cmds = list(AGENT_COMMANDS.get(agent_id, []))
    AGENT_COMMANDS[agent_id].clear()
    return {"agent_id": agent_id, "commands": cmds}


# ==========================================
# FRONTEND (dashboard) servit de acelasi server: http://127.0.0.1:5000/
# (declarat ultimul, ca sa nu acopere rutele /api/*)
# ==========================================
@app.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(os.path.join(FRONTEND_DIR, "templates", "index.html"))


app.mount("/static", StaticFiles(directory=os.path.join(FRONTEND_DIR, "static")), name="static")