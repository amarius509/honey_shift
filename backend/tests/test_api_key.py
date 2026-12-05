"""Teste pentru protecția X-API-Key.

Rulare (din rădăcina proiectului, cu .venv activ):
    cd backend && python -m pytest tests -v
"""
import os
import sys
import tempfile

import pytest

# Bază de date separată + cheie de test, setate ÎNAINTE de importul aplicației.
_tmp = tempfile.mkdtemp(prefix="honeyshare_test_")
os.environ["HONEYSHARE_DB_PATH"] = os.path.join(_tmp, "test.db")
os.environ["AGENT_API_KEY"] = "test-key-123"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402

client = TestClient(main.app)
GOOD = {"X-API-Key": "test-key-123"}

HEARTBEAT = {
    "agent_id": "AGENT-001", "hostname": "kali", "monitor_running": True,
    "tracked_files": 3, "timestamp": "2026-12-05T10:00:00Z",
}
EVENT = {
    "event_id": "ev-1", "document_id": "HS-001", "agent_id": "AGENT-001",
    "event_type": "FILE_MODIFIED", "source": "inotify", "timestamp": "2026-12-05T10:00:00Z",
    "process_name": None, "username": None, "is_test": True, "test_id": None,
}
REPORT = {
    "agent_id": "AGENT-001", "document_id": "HS-001", "file_exists": True,
    "integrity_ok": True, "timestamp": "2026-12-05T10:00:00Z",
}

# (metodă, url, json/params) — toate endpoint-urile folosite de agent
PROTECTED = [
    ("post", "/api/events", {"json": EVENT}),
    ("post", "/api/agents/heartbeat", {"json": HEARTBEAT}),
    ("post", "/api/health/report", {"json": REPORT}),
    ("get", "/api/health/test/pending", {"params": {"agent_id": "AGENT-001"}}),
    ("get", "/api/agents/AGENT-001/commands", {}),
]

# endpoint-uri care rămân publice în acest pas (dashboard / pixel)
PUBLIC = [("get", "/api/ping"), ("get", "/api/stats"), ("get", "/api/agents"),
          ("get", "/api/incidents"), ("get", "/api/events"), ("get", "/api/health")]


@pytest.mark.parametrize("method,url,kw", PROTECTED)
def test_missing_key_is_401(method, url, kw):
    r = getattr(client, method)(url, **kw)
    assert r.status_code == 401
    assert r.json() == {"status": "error", "message": "Missing or invalid API key"}


@pytest.mark.parametrize("method,url,kw", PROTECTED)
def test_wrong_key_is_401(method, url, kw):
    r = getattr(client, method)(url, headers={"X-API-Key": "gresita"}, **kw)
    assert r.status_code == 401


@pytest.mark.parametrize("method,url,kw", PROTECTED)
def test_correct_key_passes(method, url, kw):
    r = getattr(client, method)(url, headers=GOOD, **kw)
    assert r.status_code in (200, 201), r.text


def test_non_ascii_key_is_401_not_500():
    r = client.get("/api/agents/AGENT-001/commands", headers={"X-API-Key": "cheie-ă".encode("utf-8")})
    assert r.status_code == 401


def test_invalid_body_without_key_is_still_401():
    r = client.post("/api/events", json={"foo": "bar"})
    assert r.status_code == 401


@pytest.mark.parametrize("method,url", PUBLIC)
def test_public_endpoints_need_no_key(method, url):
    assert getattr(client, method)(url).status_code == 200


def test_rejected_requests_become_one_deduplicated_incident():
    for _ in range(3):
        client.post("/api/events", json=EVENT, headers={"X-API-Key": "supersecret-wrong"})
    incidents = [i for i in client.get("/api/incidents").json()
                 if i["agent_id"] == "BACKEND-GUARD" and i["summary"].startswith("Unauthorized API access")]
    assert len(incidents) == 1
    assert incidents[0]["event_count"] >= 3
    assert incidents[0]["status"] == "open"
    assert "supersecret-wrong" not in str(client.get("/api/incidents").json())  # cheia nu e logată


def test_server_without_configured_key_fails_closed(monkeypatch):
    monkeypatch.delenv("AGENT_API_KEY")
    r = client.get("/api/agents/AGENT-001/commands", headers=GOOD)
    assert r.status_code == 500
    assert "AGENT_API_KEY" in r.json()["message"]
