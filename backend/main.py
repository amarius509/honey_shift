import os
import json
import uuid
import sqlite3
from datetime import datetime, timezone
from typing import Optional
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from generators import generate_canary_docx, generate_canary_pdf

app = FastAPI(title="HoneyShare Backend & Token Engine", version="1.0.0")

# Permite apeluri din orice frontend (React / Streamlit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DB_PATH = "honeyshare.db"

# Pixel GIF transparent 1x1 returnat la deschiderea documentului
TRANSPARENT_PIXEL = (
    b"\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff"
    b"\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00"
    b"\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b"
)


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        email TEXT UNIQUE NOT NULL,
        full_name TEXT NOT NULL,
        department TEXT NOT NULL,
        status TEXT DEFAULT 'ACTIVE'
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS honeytokens (
        token_id TEXT PRIMARY KEY,
        filename TEXT NOT NULL,
        file_type TEXT NOT NULL,
        folder TEXT NOT NULL,
        assigned_user_email TEXT NOT NULL,
        filepath TEXT NOT NULL,
        status TEXT DEFAULT 'ARMED',
        created_at TEXT NOT NULL
    )
    """)

    cur.execute("""
    CREATE TABLE IF NOT EXISTS alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        token_id TEXT NOT NULL,
        triggered_at TEXT NOT NULL,
        source_ip TEXT NOT NULL,
        user_agent TEXT NOT NULL,
        action_type TEXT NOT NULL,
        correlated_user TEXT NOT NULL,
        folder TEXT NOT NULL,
        severity TEXT DEFAULT 'CRITICAL',
        playbook_status TEXT DEFAULT '{"account_isolated": false, "token_revoked": false, "incident_investigated": false}'
    )
    """)

    # Populăm cu 3 angajați simulați dacă tabela e goală
    cur.execute("SELECT COUNT(*) FROM users")
    if cur.fetchone()[0] == 0:
        sample_users = [
            ("andrei.popescu@companie.ro", "Andrei Popescu", "IT & DevOps", "ACTIVE"),
            ("maria.ionescu@companie.ro", "Maria Ionescu", "Finance", "ACTIVE"),
            ("vlad.georgescu@companie.ro", "Vlad Georgescu", "HR", "ACTIVE"),
        ]
        cur.executemany(
            "INSERT INTO users (email, full_name, department, status) VALUES (?, ?, ?, ?)",
            sample_users,
        )

    conn.commit()
    conn.close()


init_db()


# --- MODELE PYDANTIC ---
class CreateTokenRequest(BaseModel):
    filename: str
    file_type: str = "DOCX"  # DOCX sau PDF
    folder: str = "/Finance/Confidential"
    assigned_user_email: str = "andrei.popescu@companie.ro"
    decoy_type: str = "credentials"  # credentials sau salaries
    base_url: str = "http://localhost:8000"  # Poate fi înlocuit cu URL de ngrok în demo


class PlaybookActionRequest(BaseModel):
    alert_id: int
    action: str  # "isolate_account", "revoke_token", "investigate"


# --- ENDPOINT-URI ---

@app.get("/api/users")
def list_users():
    conn = get_db()
    users = [dict(row) for row in conn.execute("SELECT * FROM users").fetchall()]
    conn.close()
    return users


@app.post("/api/users/{email}/reset")
def reset_user(email: str):
    """Reactivează un cont blocat (util pentru resetarea demo-ului)."""
    conn = get_db()
    conn.execute("UPDATE users SET status = 'ACTIVE' WHERE email = ?", (email,))
    conn.commit()
    conn.close()
    return {"message": f"Contul {email} a fost reactivat."}


@app.post("/api/tokens/generate")
def generate_honeytoken(payload: CreateTokenRequest):
    token_id = f"hs-{uuid.uuid4().hex[:8]}"
    tracking_url = f"{payload.base_url.rstrip('/')}/track/{token_id}"

    file_type = payload.file_type.upper()
    if file_type == "PDF":
        filepath = generate_canary_pdf(token_id, payload.filename, tracking_url, payload.decoy_type)
    else:
        file_type = "DOCX"
        filepath = generate_canary_docx(token_id, payload.filename, tracking_url, payload.decoy_type)

    created_at = datetime.now(timezone.utc).isoformat()
    conn = get_db()
    conn.execute(
        """
        INSERT INTO honeytokens (token_id, filename, file_type, folder, assigned_user_email, filepath, status, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 'ARMED', ?)
        """,
        (
            token_id,
            os.path.basename(filepath),
            file_type,
            payload.folder,
            payload.assigned_user_email,
            filepath,
            created_at,
        ),
    )
    conn.commit()
    conn.close()

    return {
        "token_id": token_id,
        "filename": os.path.basename(filepath),
        "tracking_url": tracking_url,
        "download_url": f"/api/tokens/{token_id}/download",
        "status": "ARMED",
    }


@app.get("/api/tokens")
def list_tokens():
    conn = get_db()
    tokens = [dict(row) for row in conn.execute("SELECT * FROM honeytokens ORDER BY created_at DESC").fetchall()]
    conn.close()
    return tokens


@app.get("/api/tokens/{token_id}/download")
def download_token_file(token_id: str, request: Request, user_email: Optional[str] = None, simulate_alert: bool = True):
    """
    Descarcă fișierul capcană.
    Dacă simulate_alert=True, declanșează automat și alerta de exfiltrare din Cloud Drive.
    """
    conn = get_db()
    token = conn.execute("SELECT * FROM honeytokens WHERE token_id = ?", (token_id,)).fetchone()
    if not token:
        conn.close()
        raise HTTPException(status_code=404, detail="Token inexistent")

    # Verificăm dacă utilizatorul care încearcă descărcarea este deja blocat
    actor_email = user_email or token["assigned_user_email"]
    user = conn.execute("SELECT * FROM users WHERE email = ?", (actor_email,)).fetchone()
    if user and user["status"] == "ISOLATED":
        conn.close()
        raise HTTPException(status_code=403, detail="ACCESS DENIED: Contul este izolat de politica de securitate!")

    if simulate_alert:
        _record_trigger(
            conn=conn,
            token=token,
            source_ip=request.client.host if request.client else "127.0.0.1",
            user_agent=request.headers.get("user-agent", "CompanyCloud-WebUI"),
            action_type="FILE_DOWNLOADED_FROM_DRIVE",
            actor_email=actor_email,
        )

    conn.close()
    return FileResponse(path=token["filepath"], filename=token["filename"])


def _record_trigger(conn, token, source_ip: str, user_agent: str, action_type: str, actor_email: Optional[str] = None):
    now = datetime.now(timezone.utc).isoformat()
    correlated_user = actor_email or token["assigned_user_email"]

    # Marcăm token-ul ca fiind compromis (dacă nu era deja revocat)
    if token["status"] != "REVOKED":
        conn.execute("UPDATE honeytokens SET status = 'COMPROMISED' WHERE token_id = ?", (token["token_id"],))

    conn.execute(
        """
        INSERT INTO alerts (token_id, triggered_at, source_ip, user_agent, action_type, correlated_user, folder)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (token["token_id"], now, source_ip, user_agent, action_type, correlated_user, token["folder"]),
    )
    conn.commit()


@app.get("/track/{token_id}")
def track_honeytoken(token_id: str, request: Request):
    """
    Endpoint apelat automat când fișierul .docx sau link-ul din .pdf este deschis.
    """
    conn = get_db()
    token = conn.execute("SELECT * FROM honeytokens WHERE token_id = ?", (token_id,)).fetchone()

    if token:
        source_ip = request.headers.get("x-forwarded-for", request.client.host if request.client else "unknown")
        user_agent = request.headers.get("user-agent", "Unknown Document Viewer")
        _record_trigger(
            conn=conn,
            token=token,
            source_ip=source_ip,
            user_agent=user_agent,
            action_type="CANARY_BEACON_OPENED",
        )

    conn.close()
    return Response(content=TRANSPARENT_PIXEL, media_type="image/gif")


@app.get("/api/alerts")
def get_alerts():
    conn = get_db()
    rows = conn.execute("""
        SELECT a.*, h.filename, h.file_type, h.status as token_status, u.status as user_status, u.department
        FROM alerts a
        LEFT JOIN honeytokens h ON a.token_id = h.token_id
        LEFT JOIN users u ON a.correlated_user = u.email
        ORDER BY a.id DESC
    """).fetchall()
    conn.close()

    results = []
    for r in rows:
        item = dict(r)
        item["playbook_status"] = json.loads(item["playbook_status"])
        results.append(item)
    return results


@app.post("/api/playbook/execute")
def execute_playbook(payload: PlaybookActionRequest):
    """
    Execută pașii de răspuns la incident:
    - isolate_account: blochează utilizatorul compromis
    - revoke_token: marchează token-ul ca REVOKED
    - investigate: marchează incidentul ca investigat
    """
    conn = get_db()
    alert = conn.execute("SELECT * FROM alerts WHERE id = ?", (payload.alert_id,)).fetchone()
    if not alert:
        conn.close()
        raise HTTPException(status_code=404, detail="Alerta nu a fost găsită")

    pb_status = json.loads(alert["playbook_status"])

    if payload.action == "isolate_account":
        conn.execute("UPDATE users SET status = 'ISOLATED' WHERE email = ?", (alert["correlated_user"],))
        pb_status["account_isolated"] = True

    elif payload.action == "revoke_token":
        conn.execute("UPDATE honeytokens SET status = 'REVOKED' WHERE token_id = ?", (alert["token_id"],))
        pb_status["token_revoked"] = True

    elif payload.action == "investigate":
        pb_status["incident_investigated"] = True

    else:
        conn.close()
        raise HTTPException(status_code=400, detail="Acțiune playbook invalidă")

    conn.execute(
        "UPDATE alerts SET playbook_status = ? WHERE id = ?",
        (json.dumps(pb_status), payload.alert_id),
    )
    conn.commit()
    conn.close()

    return {
        "status": "success",
        "alert_id": payload.alert_id,
        "action_executed": payload.action,
        "playbook_status": pb_status,
    }