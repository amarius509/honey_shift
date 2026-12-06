"""Teste pentru risk_factors: explicația scorului de risc (baza SQLite temporară)."""
import sqlite3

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


def post_event(client, event_id, event_type="FILE_READ", doc="HS-001", user=None, process=None,
               ts="2026-12-06T10:00:00Z", is_test=False):
    r = client.post("/api/events", json={
        "event_id": event_id, "document_id": doc, "agent_id": "AGENT-001", "event_type": event_type,
        "source": "inotify", "timestamp": ts, "process_name": process, "username": user,
        "is_test": is_test, "test_id": None,
    })
    assert r.status_code == 201, r.text
    return r.json()


def assert_explained(incident):
    """Regula de aur: suma punctelor explicate == risk_score."""
    factors = incident["risk_factors"]
    assert isinstance(factors, list) and factors
    assert sum(f["points"] for f in factors) == incident["risk_score"]
    for f in factors:
        assert {"code", "description", "points", "details"} <= set(f)


def test_new_incident_has_explained_score(client):
    post_event(client, "e1", "FILE_READ", user="kali", process="cat")
    inc = client.get("/api/incidents").json()[0]
    assert_explained(inc)
    assert inc["risk_factors"][0]["code"] == "EVENT_CORRELATION"
    assert "FILE_READ" in inc["risk_factors"][0]["description"] and "HS-001" in inc["risk_factors"][0]["description"]


def test_every_incident_sum_matches_across_scenarios(client):
    post_event(client, "e1", "FILE_OPENED", ts="2026-12-06T10:00:00Z")
    post_event(client, "e2", "FILE_MODIFIED", user="root", process="python3", ts="2026-12-06T10:00:05Z")
    post_event(client, "e3", "FILE_DELETED", user="root", process="rm", ts="2026-12-06T22:00:00Z")
    for inc in client.get("/api/incidents").json():
        assert_explained(inc)
        detail = client.get(f"/api/incidents/{inc['incident_id']}").json()
        assert_explained(detail)
        assert detail["risk_factors"] == inc["risk_factors"]


def test_extra_event_adds_correlation_entry_and_soar_details(client):
    post_event(client, "e1", "FILE_OPENED", user="root", process="curl", ts="2026-12-06T23:00:00Z")
    post_event(client, "e2", "FILE_OPENED", user="root", process="curl", ts="2026-12-06T23:00:02Z")
    inc = client.get("/api/incidents").json()[0]
    assert_explained(inc)
    assert len(inc["risk_factors"]) >= 2
    soar = [f for f in inc["risk_factors"] if f["code"] == "SOAR_ANALYSIS"]
    if soar:  # factorii calculați de SOAR (utilizator privilegiat, proces de exfiltrare, ora) apar ca detalii
        assert soar[0]["details"] and all(isinstance(d, str) for d in soar[0]["details"])


def test_test_events_do_not_create_factors(client):
    post_event(client, "t1", "FILE_OPENED", doc="HS-TEST", is_test=True)
    assert client.get("/api/incidents").json() == []


def test_duplicate_event_does_not_change_explanation(client):
    post_event(client, "e1", "FILE_READ")
    before = client.get("/api/incidents").json()
    post_event(client, "e1", "FILE_READ")  # același event_id
    assert client.get("/api/incidents").json() == before


def test_legacy_incident_without_factors_is_reported_honestly(client):
    conn = main.get_db()
    conn.execute(
        "INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary) "
        "VALUES ('BACKEND-GUARD', 85, 'high', 'open', 'x', 'x', 1, 'flood')"
    )
    conn.commit()
    conn.close()
    inc = client.get("/api/incidents").json()[0]
    assert inc["risk_factors"][0]["code"] == "UNEXPLAINED" and inc["risk_factors"][0]["points"] == 85
    assert_explained(inc)


def test_ensure_schema_migrates_old_database(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE incidents (incident_id INTEGER PRIMARY KEY, risk_score INTEGER)")
    old.commit()
    old.close()
    monkeypatch.setattr(main, "DB_PATH", str(path))
    risk_explain.ensure_schema(main.get_db)
    risk_explain.ensure_schema(main.get_db)  # idempotent
    cols = [r[1] for r in sqlite3.connect(path).execute("PRAGMA table_info(incidents)")]
    assert "risk_factors" in cols


def test_resolve_returns_parsed_factors(client):
    post_event(client, "e1", "FILE_READ")
    inc_id = client.get("/api/incidents").json()[0]["incident_id"]
    resolved = client.post(f"/api/incidents/{inc_id}/resolve").json()
    assert resolved["status"] == "resolved"
    assert_explained(resolved)


def test_risk_analyze_endpoint_incident_is_explained(client):
    r = client.post("/api/risk/analyze", json={
        "document_id": "HS-001", "event_type": "FILE_DELETE", "agent_id": "AGENT-001",
        "username": "root", "process_name": "rm", "timestamp": "2026-12-06T23:30:00Z",
    })
    assert r.status_code == 200
    for inc in client.get("/api/incidents").json():
        assert_explained(inc)
