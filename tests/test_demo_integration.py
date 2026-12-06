"""Teste pentru problemele găsite la verificarea demo-ului (SOAR, blocarea agentului, dashboard servit de backend)."""
import pytest
from fastapi.testclient import TestClient

import main
import risk_explain


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.WATCHLIST.clear()
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    return TestClient(main.app, client=("127.0.0.1", 50000))


def analyze(client, event_type, **kw):
    body = {"document_id": "HS-001", "event_type": event_type, "agent_id": "AGENT-001",
            "timestamp": "2026-12-06T10:00:00Z", **kw}
    r = client.post("/api/risk/analyze", json=body)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("event_type,points", [
    ("FILE_OPENED", 20), ("FILE_MODIFIED", 45), ("FILE_DELETED", 55), ("FILE_MOVED", 50),
])
def test_soar_recognizes_contract_event_types(client, event_type, points):
    rep = analyze(client, event_type)
    assert f"+{points}p" in rep["factors"][0]
    assert "neobișnuită" not in rep["factors"][0]


def test_soar_high_has_no_database_error(client):
    rep = analyze(client, "FILE_DELETED", process_name="curl", username="root")
    assert rep["response_mode"] == "CONTAIN_AND_NEUTRALIZE"
    assert not any("no such column" in a for a in rep["actions_taken"])


def test_agent_ip_is_never_banned_by_soar(tmp_path, monkeypatch):
    """Un agent de pe alt calculator trimite un eveniment cu scor mare: nu trebuie blocat (429)."""
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.BANNED_IPS.clear()
    remote = TestClient(main.app, client=("192.168.1.50", 50000))
    r = remote.post("/api/events", json={
        "event_id": "e-remote", "document_id": "HS-001", "agent_id": "AGENT-001", "event_type": "FILE_DELETED",
        "source": "inotify+auditd", "timestamp": "2026-12-06T23:00:00Z", "process_name": "curl",
        "username": "root", "is_test": False, "test_id": None})
    assert r.status_code == 201
    assert "192.168.1.50" not in main.BANNED_IPS
    assert remote.get("/api/ping").status_code == 200


def test_dashboard_is_served_by_backend(client):
    r = client.get("/")
    assert r.status_code == 200 and "HoneyShare" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/api/ping").json()["status"] == "online"
