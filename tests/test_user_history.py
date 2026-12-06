"""Teste pentru GET /api/users/{username}/history (baza SQLite temporară, fără să atingă data/honeyshare.db)."""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    main.WATCHLIST.clear()
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    return TestClient(main.app, client=("127.0.0.1", 50000))  # trafic local: fără limitare de cereri


def post_event(client, event_id, username, event_type="FILE_OPENED", doc="HS-001", process="cat",
               ts="2026-12-06T10:00:00Z", is_test=False, test_id=None):
    r = client.post("/api/events", json={
        "event_id": event_id, "document_id": doc, "agent_id": "AGENT-001", "event_type": event_type,
        "source": "inotify+auditd", "timestamp": ts, "process_name": process, "username": username,
        "is_test": is_test, "test_id": test_id,
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_unknown_user_is_404_with_contract_error(client):
    r = client.get("/api/users/nobody/history")
    assert r.status_code == 404
    assert r.json() == {"status": "error", "message": "No events found for this user"}


def test_history_has_events_incidents_and_score(client):
    post_event(client, "e1", "kali", "FILE_OPENED", "HS-001", "cat", "2026-12-06T10:00:00Z")
    post_event(client, "e2", "kali", "FILE_MODIFIED", "HS-002", "python3", "2026-12-06T10:00:05Z")
    post_event(client, "e3", "alice", "FILE_OPENED", "HS-001", "less", "2026-12-06T10:01:00Z")

    r = client.get("/api/users/kali/history")
    assert r.status_code == 200
    h = r.json()
    assert h["username"] == "kali"
    assert h["event_count"] == 2
    assert [e["event_id"] for e in h["events"]] == ["e2", "e1"]  # cele mai noi primele
    assert all(e["username"] == "kali" for e in h["events"])
    assert h["first_seen"] == "2026-12-06T10:00:00Z" and h["last_seen"] == "2026-12-06T10:00:05Z"
    assert h["documents"] == ["HS-001", "HS-002"] and h["processes"] == ["cat", "python3"]
    assert h["incident_count"] >= 1 and all("incident_id" in i for i in h["incidents"])
    # explicabil: suma punctelor din breakdown == scor (până la plafon)
    assert h["cumulative_score"] == min(100, sum(b["points"] for b in h["score_breakdown"]))
    assert h["severity"] in ("low", "medium", "high")
    codes = {b["code"] for b in h["score_breakdown"]}
    assert {"FILE_OPENED", "FILE_MODIFIED", "REPEATED_ACTIVITY", "MULTIPLE_DOCUMENTS"} <= codes


def test_test_events_are_excluded(client):
    pending = client.post("/api/health/test", json={"agent_id": "AGENT-001"}).json()
    post_event(client, "t1", "kali", doc="HS-TEST", is_test=True, test_id=pending["test_id"])
    assert client.get("/api/users/kali/history").status_code == 404
    post_event(client, "e1", "kali")
    h = client.get("/api/users/kali/history").json()
    assert h["event_count"] == 1 and all(not e["is_test"] for e in h["events"])


def test_null_username_events_not_attributed(client):
    post_event(client, "e1", None)
    assert client.get("/api/users/None/history").status_code == 404


def test_score_is_capped_and_limit_works(client):
    types = ["FILE_OPENED", "FILE_READ", "FILE_MODIFIED", "FILE_MOVED", "FILE_DELETED"]
    for i in range(30):
        post_event(client, f"e{i}", "root", types[i % 5], f"HS-{i % 5:03d}", "rm", f"2026-12-06T10:00:{i:02d}Z")
    h = client.get("/api/users/root/history?limit=5").json()
    assert h["event_count"] == 30 and len(h["events"]) == 5
    assert sum(b["points"] for b in h["score_breakdown"]) > 100  # suma brută depășește plafonul
    assert h["cumulative_score"] == 100 and h["severity"] == "high"
    assert client.get("/api/users/root/history?limit=0").json()["events"] != []  # limit minim 1


def test_ip_style_usernames_from_canary_beacon(client):
    post_event(client, "b1", "203.0.113.7", process="Mozilla/5.0")
    assert client.get("/api/users/203.0.113.7/history").json()["event_count"] == 1


def test_openapi_lists_endpoint(client):
    assert "/api/users/{username}/history" in client.get("/openapi.json").json()["paths"]
