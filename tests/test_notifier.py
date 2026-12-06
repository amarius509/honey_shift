"""Teste pentru alertele Telegram (fără internet: requests.post este simulat)."""
import pytest
import requests
from fastapi.testclient import TestClient

import main
import notifier
import risk_explain

TOKEN = "123456:SECRET-TOKEN-VALUE"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.WATCHLIST.clear()
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    notifier.reset_state()
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    return TestClient(main.app, client=("127.0.0.1", 50000))


@pytest.fixture()
def configured(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")


@pytest.fixture()
def sent(monkeypatch):
    calls = []

    class Resp:
        status_code = 200

    def fake_post(url, json=None, timeout=None, **kw):
        calls.append({"url": url, "json": json, "timeout": timeout})
        return Resp()

    monkeypatch.setattr(notifier.requests, "post", fake_post)
    return calls


def event(eid, event_type="FILE_OPENED", doc="HS-001", is_test=False, test_id=None, **kw):
    return {"event_id": eid, "document_id": doc, "agent_id": "AGENT-001", "event_type": event_type,
            "source": "inotify", "timestamp": "2026-12-06T10:00:00Z", "is_test": is_test, "test_id": test_id, **kw}


def test_nothing_is_sent_when_not_configured(client, sent):
    assert client.post("/api/events", json=event("e1")).status_code == 201
    assert sent == []
    assert client.get("/api/notifications/status").json() == {"telegram_configured": False}
    assert client.post("/api/notifications/test").json()["status"] == "not_configured"


def test_real_event_sends_one_alert_with_metadata_only(client, configured, sent):
    r = client.post("/api/events", json=event("e1", username="kali", process_name="cat", source_ip="192.168.1.50"))
    assert r.status_code == 201
    assert len(sent) == 1
    call = sent[0]
    assert call["url"] == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert call["json"]["chat_id"] == "42" and call["timeout"] == notifier.TIMEOUT_SECONDS
    text = call["json"]["text"]
    for part in ("HS-001", "FILE_OPENED", "kali", "cat", "192.168.1.50", "incident #1"):
        assert part in text
    assert "parse_mode" not in call["json"]  # text simplu


def test_test_events_never_alert(client, configured, sent):
    tid = client.post("/api/health/test", json={"agent_id": "AGENT-001"}).json()["test_id"]
    client.post("/api/events", json=event("t1", doc="HS-TEST", is_test=True, test_id=tid))
    assert sent == []


def test_duplicate_event_does_not_alert_twice(client, configured, sent):
    client.post("/api/events", json=event("e1"))
    client.post("/api/events", json=event("e1"))
    assert len(sent) == 1


def test_same_incident_alerts_only_on_new_incident_or_higher_severity(client, configured, sent):
    client.post("/api/events", json=event("e1"))                      # incident nou
    n = len(sent)
    assert n == 1
    client.post("/api/events", json=event("e2"))                      # același incident, aceeași severitate
    sev1 = client.get("/api/incidents").json()[0]["severity"]
    client.post("/api/events", json=event("e3", event_type="FILE_DELETED"))
    sev2 = client.get("/api/incidents").json()[0]["severity"]
    rank = notifier.SEVERITY_RANK
    extra = len(sent) - n
    assert extra <= 2  # nu o alertă per eveniment
    assert (rank[sev2] > rank[sev1]) or extra <= 1


def test_should_notify_logic():
    notifier.reset_state()
    assert notifier.should_notify(7, "low") is True
    assert notifier.should_notify(7, "low") is False
    assert notifier.should_notify(7, "medium") is True
    assert notifier.should_notify(7, "medium") is False
    assert notifier.should_notify(7, "low") is False
    assert notifier.should_notify(7, "high") is True
    assert notifier.should_notify(8, "high") is True


def test_telegram_failure_does_not_break_event_and_token_not_leaked(client, configured, monkeypatch, caplog):
    def boom(*a, **k):
        raise requests.ConnectionError(f"connection refused to https://api.telegram.org/bot{TOKEN}/sendMessage")

    monkeypatch.setattr(notifier.requests, "post", boom)
    with caplog.at_level("DEBUG"):
        r = client.post("/api/events", json=event("e1"))
    assert r.status_code == 201
    assert len(client.get("/api/events").json()) == 1
    assert len(client.get("/api/incidents").json()) == 1
    assert TOKEN not in caplog.text


def test_telegram_http_error_returns_failed(client, configured, monkeypatch):
    class Resp:
        status_code = 401

    monkeypatch.setattr(notifier.requests, "post", lambda *a, **k: Resp())
    assert client.post("/api/notifications/test").json()["status"] == "failed"


def test_test_alert_is_marked_test_and_rate_limited(client, configured, sent):
    r = client.post("/api/notifications/test")
    assert r.json() == {"status": "sent", "is_test": True}
    assert "TEST" in sent[0]["json"]["text"] and "NU este un incident real" in sent[0]["json"]["text"]
    assert client.get("/api/incidents").json() == []
    assert client.post("/api/notifications/test").json()["status"] == "rate_limited"
    assert len(sent) == 1
    assert client.get("/api/notifications/status").json() == {"telegram_configured": True}
    assert TOKEN not in client.get("/api/notifications/status").text


def test_message_is_plain_and_long_values_are_trimmed():
    msg = notifier.build_message({"incident_id": 3, "severity": "high", "risk_score": 90},
                                 {"document_id": "HS-1", "event_type": "FILE_OPENED", "source": "inotify",
                                  "username": "<b>x</b>\n" + "a" * 500, "process_name": None, "source_ip": None},
                                 "http://127.0.0.1:5000/")
    assert "\n" not in msg.split("Utilizator: ")[1].split(" · ")[0]
    assert len(msg) < 800
    assert "local sau necunoscut" in msg and "necunoscut" in msg
