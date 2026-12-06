"""Teste pentru IP-ul sursă în backend (câmp opțional, aditiv): evenimente, pixel canary, anti-flood, istoric, raport."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

import main
import risk_explain
import source_ip as sip


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.WATCHLIST.clear()
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    return TestClient(main.app, client=("127.0.0.1", 50000))


def event(event_id, **extra):
    base = {"event_id": event_id, "document_id": "HS-001", "agent_id": "AGENT-001", "event_type": "FILE_OPENED",
            "source": "inotify+auditd", "timestamp": "2026-12-06T10:00:00Z", "process_name": "cat",
            "username": "kali", "is_test": False, "test_id": None}
    base.update(extra)
    return base


def test_event_without_source_ip_still_accepted_and_null(client):
    """Compatibilitate: agentul vechi nu trimite source_ip."""
    assert client.post("/api/events", json=event("e1")).status_code == 201
    ev = client.get("/api/events").json()[0]
    assert "source_ip" in ev and ev["source_ip"] is None


def test_event_source_ip_is_stored_and_listed(client):
    assert client.post("/api/events", json=event("e1", source_ip="192.168.1.50")).status_code == 201
    assert client.get("/api/events").json()[0]["source_ip"] == "192.168.1.50"


@pytest.mark.parametrize("bad", ["<script>alert(1)</script>", "evil.example.com", "999.1.1.1", "", "  "])
def test_invalid_source_ip_is_stored_as_null_not_rejected(client, bad):
    r = client.post("/api/events", json=event("e1", source_ip=bad))
    assert r.status_code == 201  # agentul nu trebuie să piardă evenimentul din cauza IP-ului
    assert client.get("/api/events").json()[0]["source_ip"] is None


def test_source_ip_is_normalized():
    assert sip.normalize_ip(" 192.168.001.50 ") is None  # zerouri în față: invalid în Python 3.9.5+
    assert sip.normalize_ip("::FFFF:192.168.1.5") == "::ffff:192.168.1.5"
    assert sip.normalize_ip(None) is None


def test_incident_details_and_list_have_source_ips(client):
    client.post("/api/events", json=event("e1", source_ip="192.168.1.50"))
    client.post("/api/events", json=event("e2", source_ip="10.0.0.9"))
    client.post("/api/events", json=event("e3"))  # local
    inc = client.get("/api/incidents").json()[0]
    assert inc["source_ips"] == ["10.0.0.9", "192.168.1.50"]
    detail = client.get(f"/api/incidents/{inc['incident_id']}").json()
    assert detail["source_ips"] == ["10.0.0.9", "192.168.1.50"]
    assert {e["event_id"]: e["source_ip"] for e in detail["events"]} == {
        "e1": "192.168.1.50", "e2": "10.0.0.9", "e3": None}


def test_test_events_do_not_leak_ip_into_incident(client):
    client.post("/api/events", json=event("e1", source_ip="192.168.1.50"))
    client.post("/api/events", json=event("t1", is_test=True, test_id="x", source_ip="203.0.113.5"))
    inc = client.get("/api/incidents").json()[0]
    assert inc["source_ips"] == ["192.168.1.50"]


def test_canary_pixel_records_client_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    remote = TestClient(main.app, client=("203.0.113.77", 40000))
    assert remote.get("/track/HS-009").status_code == 200
    ev = remote.get("/api/events").json()[0]
    assert ev["source"] == "canary_beacon" and ev["source_ip"] == "203.0.113.77"
    assert ev["username"] == "203.0.113.77"  # convenția existentă rămâne (istoricul pe IP merge ca înainte)
    inc = remote.get("/api/incidents").json()[0]
    assert inc["source_ips"] == ["203.0.113.77"]
    hist = remote.get("/api/users/203.0.113.77/history").json()
    assert hist["source_ips"] == ["203.0.113.77"]


def test_antiflood_incident_shows_blocked_ip(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(main, "RATE_LIMIT_MAX_REQUESTS", 3)
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    attacker = TestClient(main.app, client=("198.51.100.23", 40000))
    codes = [attacker.get("/api/ping").status_code for _ in range(6)]
    assert 429 in codes
    local = TestClient(main.app, client=("127.0.0.1", 50000))
    guard = [i for i in local.get("/api/incidents").json() if i["agent_id"] == "BACKEND-GUARD"]
    assert guard and guard[0]["source_ips"] == ["198.51.100.23"]
    assert local.get(f"/api/incidents/{guard[0]['incident_id']}").json()["source_ips"] == ["198.51.100.23"]


def test_user_history_lists_source_ips_and_events_carry_them(client):
    client.post("/api/events", json=event("e1", source_ip="192.168.1.50"))
    client.post("/api/events", json=event("e2", source_ip="192.168.1.51"))
    h = client.get("/api/users/kali/history").json()
    assert h["source_ips"] == ["192.168.1.50", "192.168.1.51"]
    assert {e["source_ip"] for e in h["events"]} == {"192.168.1.50", "192.168.1.51"}


def test_recommendation_mentions_remote_ip(client):
    client.post("/api/events", json=event("e1", source_ip="192.168.1.50"))
    inc_id = client.get("/api/incidents").json()[0]["incident_id"]
    reasons = client.get(f"/api/incidents/{inc_id}").json()["recommendation"]["reasons"]
    assert any("192.168.1.50" in r for r in reasons)


def test_report_contains_source_ip_markdown_and_pdf(client):
    client.post("/api/events", json=event("e1", source_ip="192.168.1.50"))
    client.post("/api/events", json=event("e2"))
    inc_id = client.get("/api/incidents").json()[0]["incident_id"]
    md = client.get(f"/api/incidents/{inc_id}/report?format=md").text
    assert "| IP sursă | 192.168.1.50 |" in md
    assert "| 192.168.1.50 |" in md and "local / necunoscut" in md
    pdf = client.get(f"/api/incidents/{inc_id}/report?format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_old_database_gets_source_ip_columns(tmp_path, monkeypatch):
    """O bază creată înainte de această funcție este migrată la pornire, fără pierderea datelor."""
    db = tmp_path / "old.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE events (event_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, agent_id TEXT NOT NULL, "
                 "event_type TEXT NOT NULL, source TEXT NOT NULL, timestamp TEXT NOT NULL, process_name TEXT, "
                 "username TEXT, is_test INTEGER DEFAULT 0, test_id TEXT, incident_id INTEGER)")
    conn.execute("INSERT INTO events VALUES ('old','HS-001','AGENT-001','FILE_OPENED','inotify','2026-12-05T10:00:00Z',"
                 "NULL,NULL,0,NULL,NULL)")
    conn.execute("CREATE TABLE incidents (incident_id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id TEXT NOT NULL, "
                 "risk_score INTEGER NOT NULL, severity TEXT NOT NULL, status TEXT NOT NULL, first_seen TEXT NOT NULL, "
                 "last_seen TEXT NOT NULL, event_count INTEGER NOT NULL, summary TEXT NOT NULL)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(main, "DB_PATH", str(db))
    main.init_db()
    main.init_db()  # idempotent
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    old = c.get("/api/events").json()[0]
    assert old["event_id"] == "old" and old["source_ip"] is None
    assert c.post("/api/events", json=event("new", source_ip="10.1.1.1")).status_code == 201
