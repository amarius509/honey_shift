"""Teste pentru `recommendation` (recomandare de răspuns): reguli pure + API + raport."""
import pytest
from fastapi.testclient import TestClient

import main
import recommendation
import risk_explain


def ev(event_type="FILE_OPENED", user=None, process=None, is_test=False):
    return {"event_type": event_type, "username": user, "process_name": process, "is_test": is_test}


def rec(score, events, status="open", prior=None):
    return recommendation.recommend({"risk_score": score, "status": status}, events, prior or {})


# ---------------------------------------------------------------- reguli pure
def test_low_score_is_monitor():
    r = rec(20, [ev(user="kali", process="cat")])
    assert r["action"] == "MONITOR" and r["priority"] == "low" and r["requires_human_decision"] is True


def test_high_score_with_modification_or_transfer_tool_isolates_host():
    r = rec(90, [ev("FILE_MODIFIED", "kali", "vim")])
    assert r["action"] == "ISOLATE_HOST" and any("modificate" in x for x in r["reasons"])
    r = rec(85, [ev("FILE_OPENED", "kali", "curl")])
    assert r["action"] == "ISOLATE_HOST" and any("curl" in x for x in r["reasons"])
    assert any("blocarea temporară a contului: kali" in x for x in r["reasons"])  # alternativă menționată


def test_high_score_plain_open_by_known_user_blocks_account():
    r = rec(75, [ev("FILE_OPENED", "alice", "cat")])
    assert r["action"] == "BLOCK_ACCOUNT" and any("alice" in x for x in r["reasons"])


def test_medium_score_blocks_only_on_recurrence():
    assert rec(50, [ev(user="alice", process="cat")])["action"] == "MONITOR"
    r = rec(50, [ev(user="alice", process="cat")], prior={"alice": 2})
    assert r["action"] == "BLOCK_ACCOUNT" and any("recidivă" in x for x in r["reasons"])


def test_root_is_never_blocked():
    r = rec(75, [ev("FILE_OPENED", "root", "cat")])
    assert r["action"] == "ISOLATE_HOST"
    r = rec(50, [ev("FILE_OPENED", "root", "cat")], prior={"root": 3})
    assert r["action"] == "MONITOR" and any("auth.log" in x for x in r["reasons"])


def test_unknown_user_cannot_be_blocked():
    r = rec(80, [ev("FILE_OPENED")])
    assert r["action"] == "ISOLATE_HOST" and any("necunoscut" in x for x in r["reasons"])
    r = rec(30, [ev("FILE_OPENED")])
    assert r["action"] == "MONITOR"


def test_ip_username_is_external_not_an_account():
    r = rec(80, [ev("FILE_OPENED", "203.0.113.7", "Mozilla/5.0")])
    assert r["action"] == "ISOLATE_HOST" and any("surse externe" in x for x in r["reasons"])


def test_resolved_incident_needs_no_action_and_test_events_ignored():
    assert rec(90, [ev("FILE_DELETED", "kali", "rm")], status="resolved")["action"] == "NONE"
    r = rec(20, [ev("FILE_DELETED", "kali", "curl", is_test=True)])
    assert r["action"] == "MONITOR" and not any("curl" in x for x in r["reasons"])


def test_every_recommendation_has_steps_note_and_reasons():
    for score in (10, 50, 90):
        for events in ([ev()], [ev("FILE_DELETED", "kali", "rm")]):
            r = rec(score, events)
            assert r["steps"] and r["reasons"] and "nu execută nicio acțiune" in r["note"]
            assert r["action"] in recommendation.LABELS and r["label"] == recommendation.LABELS[r["action"]]


# ---------------------------------------------------------------- API
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.WATCHLIST.clear()
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    return TestClient(main.app, client=("127.0.0.1", 50000))


def post_event(client, event_id, event_type="FILE_OPENED", user="kali", process="cat", ts="2026-12-06T10:00:00Z", agent="AGENT-001"):
    r = client.post("/api/events", json={
        "event_id": event_id, "document_id": "HS-001", "agent_id": agent, "event_type": event_type,
        "source": "inotify+auditd", "timestamp": ts, "process_name": process, "username": user,
        "is_test": False, "test_id": None,
    })
    assert r.status_code == 201, r.text


def test_incident_detail_has_recommendation(client):
    post_event(client, "e1", "FILE_MODIFIED", "kali", "vim", ts="2026-12-06T23:00:00Z")
    iid = client.get("/api/incidents").json()[0]["incident_id"]
    detail = client.get(f"/api/incidents/{iid}").json()
    r = detail["recommendation"]
    assert r["action"] in ("ISOLATE_HOST", "BLOCK_ACCOUNT", "MONITOR") and r["reasons"] and r["requires_human_decision"]
    assert "recommendation" not in client.get("/api/incidents").json()[0]  # doar în detalii


def test_resolve_then_detail_says_no_action(client):
    post_event(client, "e1", "FILE_MODIFIED", "kali", "vim")
    iid = client.get("/api/incidents").json()[0]["incident_id"]
    client.post(f"/api/incidents/{iid}/resolve")
    assert client.get(f"/api/incidents/{iid}").json()["recommendation"]["action"] == "NONE"


def test_recurrence_across_incidents_is_detected(client):
    post_event(client, "e1", "FILE_OPENED", "alice", "cat", ts="2026-12-06T10:00:00Z", agent="AGENT-001")
    first = client.get("/api/incidents").json()[0]["incident_id"]
    client.post(f"/api/incidents/{first}/resolve")
    post_event(client, "e2", "FILE_OPENED", "alice", "cat", ts="2026-12-06T11:00:00Z", agent="AGENT-001")
    newest = client.get("/api/incidents").json()[0]
    assert newest["incident_id"] != first
    r = client.get(f"/api/incidents/{newest['incident_id']}").json()["recommendation"]
    assert any("alice" in x and "recidivă" in x for x in r["reasons"])


def test_report_contains_recommendation(client):
    post_event(client, "e1", "FILE_MODIFIED", "kali", "vim")
    iid = client.get("/api/incidents").json()[0]["incident_id"]
    text = client.get(f"/api/incidents/{iid}/report").text
    assert "## 3. Recomandare de răspuns" in text and "decizia aparține unui om" in text
    assert "## 4. Documente" in text and "## 5. Cronologie" in text
    assert client.get(f"/api/incidents/{iid}/report?format=pdf").content.startswith(b"%PDF")
