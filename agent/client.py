
"""HoneyShare agent - client HTTP către backend (cu coadă și retry)."""
import logging
import os
import socket
import threading
from collections import deque
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv

load_dotenv()

BACKEND_URL = os.environ.get("BACKEND_URL", "http://127.0.0.1:5000").rstrip("/")
AGENT_ID = os.environ.get("AGENT_ID", "AGENT-001")
API_KEY = os.environ.get("API_KEY", "")  # opțional; se va folosi când backend-ul cere cheie
TIMEOUT = 3

log = logging.getLogger("honeyshare.client")
_queue = deque(maxlen=1000)  # evenimente care încă nu au ajuns la server
_lock = threading.Lock()


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _headers():
    h = {"Content-Type": "application/json"}
    if API_KEY:
        h["X-API-Key"] = API_KEY
    return h


def _post(path, payload):
    """Întoarce 'ok', 'retry' (server căzut/eroare 5xx) sau 'drop' (cerere respinsă, 4xx)."""
    try:
        r = requests.post(BACKEND_URL + path, json=payload, headers=_headers(), timeout=TIMEOUT)
    except requests.RequestException as e:
        log.warning("backend indisponibil (%s): %s", path, e.__class__.__name__)
        return "retry"
    if r.status_code < 300:
        return "ok"
    if r.status_code >= 500:
        log.warning("eroare server %s la %s", r.status_code, path)
        return "retry"
    log.error("cerere respinsă %s la %s: %s", r.status_code, path, r.text[:200])
    return "drop"


def flush():
    """Trimite evenimentele din coadă, în ordine; se oprește la prima eroare de rețea."""
    with _lock:
        while _queue:
            result = _post("/api/events", _queue[0])
            if result == "retry":
                return False
            _queue.popleft()  # ok sau drop
    return True


def send_event(event):
    with _lock:
        _queue.append(event)
    return flush()


def send_heartbeat(tracked_files, monitor_running=True):
    payload = {
        "agent_id": AGENT_ID,
        "hostname": socket.gethostname(),
        "monitor_running": monitor_running,
        "tracked_files": tracked_files,
        "timestamp": now_iso(),
    }
    return _post("/api/agents/heartbeat", payload) == "ok"


def send_health_report(document_id, file_exists, integrity_ok):
    payload = {
        "agent_id": AGENT_ID,
        "document_id": document_id,
        "file_exists": file_exists,
        "integrity_ok": integrity_ok,
        "timestamp": now_iso(),
    }
    return _post("/api/health/report", payload) == "ok"


def get_pending_tests():
    """Întoarce lista testelor pending pentru acest agent (listă goală dacă serverul e indisponibil)."""
    try:
        r = requests.get(BACKEND_URL + "/api/health/test/pending", params={"agent_id": AGENT_ID},
                         headers=_headers(), timeout=TIMEOUT)
        return r.json() if r.status_code == 200 else []
    except (requests.RequestException, ValueError):
        return []


def get_documents():
    """Lista documentelor cunoscute de backend, sau None dacă serverul nu răspunde."""
    try:
        r = requests.get(BACKEND_URL + "/api/documents", headers=_headers(), timeout=TIMEOUT)
        return r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        return None
