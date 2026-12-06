"""Teste pentru „Detecție dovedită”: GET /api/health/coverage + self-testul care dovedește 4 tipuri de detecție."""
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import coverage_proof
import main
import risk_explain

NOW = datetime.now(timezone.utc)
TYPES = ["FILE_OPENED", "FILE_MODIFIED", "FILE_MOVED", "FILE_DELETED"]


def iso(delta_seconds=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.WATCHLIST.clear()
    main.BANNED_IPS.clear()
    main.REQUEST_HISTORY.clear()
    return TestClient(main.app, client=("127.0.0.1", 50000))


def heartbeat(client, running=True, ts=None):
    r = client.post("/api/agents/heartbeat", json={"agent_id": "AGENT-001", "hostname": "kali", "monitor_running": running,
                                                   "tracked_files": 1, "timestamp": ts or iso()})
    assert r.status_code == 200


def add_doc(client, doc_id="HS-001"):
    conn = main.get_db()
    conn.execute("INSERT INTO documents VALUES (?,?,?,?,?,?,?)",
                 (doc_id, f"{doc_id}.csv", "HR", f"/tmp/{doc_id}.csv", "abc", "AGENT-001", iso()))
    conn.commit()
    conn.close()


def report(client, doc_id="HS-001", exists=True, ok=True, ts=None):
    r = client.post("/api/health/report", json={"agent_id": "AGENT-001", "document_id": doc_id, "file_exists": exists,
                                                "integrity_ok": ok, "timestamp": ts or iso()})
    assert r.status_code == 201


def run_test(client, types=TYPES, age=0):
    """Simulează un self-test: POST /api/health/test, apoi agentul trimite evenimentele de test."""
    test_id = client.post("/api/health/test", json={"agent_id": "AGENT-001"}).json()["test_id"]
    for i, t in enumerate(types):
        r = client.post("/api/events", json={
            "event_id": f"{test_id}-{i}", "document_id": "HS-TEST", "agent_id": "AGENT-001", "event_type": t,
            "source": "inotify", "timestamp": iso(i), "is_test": True, "test_id": test_id})
        assert r.status_code == 201
    if age:  # îmbătrânește testul DUPĂ ce a fost confirmat (ca și cum ar fi rulat acum `age` secunde)
        conn = main.get_db()
        conn.execute("UPDATE health_tests SET created_at = ? WHERE test_id = ?", (iso(-age), test_id))
        conn.execute("UPDATE events SET timestamp = ? WHERE test_id = ?", (iso(-age), test_id))
        conn.commit()
        conn.close()
    return test_id


def coverage(client):
    r = client.get("/api/health/coverage")
    assert r.status_code == 200, r.text
    return r.json()


def check(cov, check_id):
    return next(c for c in cov["checks"] if c["id"] == check_id)


def healthy(client):
    heartbeat(client)
    add_doc(client)
    report(client)
    return run_test(client)


def test_empty_database_is_unverified_zero(client):
    cov = coverage(client)
    assert cov["status"] == "UNVERIFIED"
    assert cov["coverage_percent"] == 0
    assert cov["last_test_at"] is None and cov["last_proof_at"] is None
    assert cov["test_history"] == []
    assert len(cov["missing"]) == 6
    assert all(c["status"] == "unproven" for c in cov["checks"] if c["required"])


def test_fully_proven_is_verified_100(client):
    test_id = healthy(client)
    cov = coverage(client)
    assert cov["status"] == "VERIFIED"
    assert cov["coverage_percent"] == 100
    assert cov["missing"] == []
    for c in cov["checks"]:
        if c["required"]:
            assert c["status"] == "proven", c
            assert c["proven_at"] and c["age_seconds"] is not None
    assert cov["last_proof_at"]
    assert cov["documents"]["total"] == 1 and cov["documents"]["verified_now"] == 1
    assert cov["test_history"][0]["test_id"] == test_id
    assert cov["test_history"][0]["status"] == "passed"
    assert cov["test_history"][0]["missing_event_types"] == []


def test_self_test_events_never_create_incidents(client):
    healthy(client)
    assert client.get("/api/incidents").json() == []
    assert client.get("/api/stats").json()["total_events"] == 0
    assert client.get("/api/stats").json()["open_incidents"] == 0


def test_old_agent_proves_only_opened_rest_fails_after_test_finished(client):
    heartbeat(client)
    add_doc(client)
    report(client)
    run_test(client, types=["FILE_OPENED"], age=60)  # test vechi de 60 s, a trimis doar OPENED
    cov = coverage(client)
    assert check(cov, "detect_opened")["status"] == "proven"
    for cid in ("detect_modified", "detect_moved", "detect_deleted"):
        assert check(cov, cid)["status"] == "failed"
    assert cov["status"] == "DEGRADED"
    assert cov["coverage_percent"] == 50  # heartbeat + opened + integrity din 6
    assert len(cov["missing"]) == 3
    assert cov["test_history"][0]["missing_event_types"] == ["FILE_MODIFIED", "FILE_MOVED", "FILE_DELETED"]


def test_running_test_does_not_mark_missing_types_failed(client):
    heartbeat(client)
    add_doc(client)
    report(client)
    run_test(client, types=["FILE_OPENED"])  # test proaspăt, restul pașilor încă vin
    cov = coverage(client)
    assert check(cov, "detect_modified")["status"] == "unproven"
    assert cov["status"] == "UNVERIFIED"


def test_agent_offline_degrades(client):
    heartbeat(client, ts=iso(-60))
    add_doc(client)
    report(client)
    run_test(client)
    cov = coverage(client)
    assert check(cov, "heartbeat")["status"] == "failed"
    assert cov["status"] == "DEGRADED"
    assert cov["coverage_percent"] < 100


def test_monitor_not_running_degrades(client):
    healthy(client)
    heartbeat(client, running=False)
    cov = coverage(client)
    assert check(cov, "heartbeat")["status"] == "failed"
    assert cov["status"] == "DEGRADED"


def test_failed_integrity_degrades_and_recovers(client):
    healthy(client)
    report(client, ok=False)
    cov = coverage(client)
    assert check(cov, "integrity")["status"] == "failed"
    assert cov["status"] == "DEGRADED"
    assert cov["documents"]["items"][0]["status"] == "failed"
    report(client, ok=True)
    assert coverage(client)["status"] == "VERIFIED"


def test_missing_file_counts_as_failed(client):
    healthy(client)
    report(client, exists=False, ok=False)
    assert check(coverage(client), "integrity")["status"] == "failed"


def test_stale_integrity_report_is_not_proof(client):
    heartbeat(client)
    add_doc(client)
    report(client, ts=iso(-600))
    run_test(client)
    cov = coverage(client)
    assert check(cov, "integrity")["status"] == "stale"
    assert cov["status"] == "DEGRADED"


def test_partial_integrity_gives_partial_credit(client):
    healthy(client)
    add_doc(client, "HS-002")  # document nou, încă fără raport
    cov = coverage(client)
    assert check(cov, "integrity")["status"] == "partial"
    assert cov["coverage_percent"] == round(100 * (5 + 0.5) / 6)
    assert cov["status"] == "UNVERIFIED"
    assert {i["document_id"]: i["status"] for i in cov["documents"]["items"]} == {"HS-001": "verified", "HS-002": "unverified"}
    report(client, "HS-002")  # agentul verifică imediat documentul nou
    assert coverage(client)["status"] == "VERIFIED"


def test_proof_expires_after_ttl(client, monkeypatch):
    healthy(client)
    monkeypatch.setattr(coverage_proof, "PROOF_TTL_SECONDS", 1)
    time.sleep(2.1)
    heartbeat(client)
    report(client)
    cov = coverage(client)
    assert check(cov, "detect_opened")["status"] == "stale"
    assert cov["status"] == "DEGRADED"
    assert cov["proof_ttl_seconds"] == 1


def test_forged_test_event_without_real_test_is_no_proof(client):
    heartbeat(client)
    add_doc(client)
    report(client)
    client.post("/api/events", json={
        "event_id": "fake-1", "document_id": "HS-TEST", "agent_id": "AGENT-001", "event_type": "FILE_OPENED",
        "source": "inotify", "timestamp": iso(), "is_test": True, "test_id": "does-not-exist"})
    assert check(coverage(client), "detect_opened")["status"] == "unproven"


def test_real_events_are_not_proof(client):
    heartbeat(client)
    client.post("/api/events", json={
        "event_id": "real-1", "document_id": "HS-001", "agent_id": "AGENT-001", "event_type": "FILE_OPENED",
        "source": "inotify", "timestamp": iso(), "is_test": False})
    assert check(coverage(client), "detect_opened")["status"] == "unproven"


def test_attribution_is_optional_and_outside_percent(client):
    healthy(client)
    assert check(coverage(client), "attribution")["status"] == "unproven"
    assert coverage(client)["coverage_percent"] == 100
    client.post("/api/events", json={
        "event_id": "real-2", "document_id": "HS-001", "agent_id": "AGENT-001", "event_type": "FILE_OPENED",
        "source": "inotify+auditd", "timestamp": iso(), "username": "kali", "is_test": False})
    cov = coverage(client)
    assert check(cov, "attribution")["status"] == "observed"
    assert check(cov, "attribution")["required"] is False
    assert cov["coverage_percent"] == 100


def test_history_marks_expired_pending_as_failed_and_limits_to_10(client):
    heartbeat(client)
    for _ in range(12):
        client.post("/api/health/test", json={"agent_id": "AGENT-001"})
    conn = main.get_db()
    conn.execute("UPDATE health_tests SET created_at = ?", (iso(-120),))
    conn.commit()
    conn.close()
    hist = coverage(client)["test_history"]
    assert len(hist) == 10
    assert all(h["status"] == "failed" and h["is_test"] for h in hist)


def test_agent_id_filter(client):
    healthy(client)
    r = client.get("/api/health/coverage", params={"agent_id": "AGENT-999"})
    assert r.status_code == 200
    assert r.json()["status"] == "UNVERIFIED" and r.json()["coverage_percent"] == 0


def test_existing_health_endpoint_unchanged(client):
    healthy(client)
    body = client.get("/api/health").json()
    assert set(body) == {"protection_status", "agent_status", "last_test_status", "documents"}
    assert body["protection_status"] == "VERIFIED"


def test_coverage_endpoint_only_reads(client):
    healthy(client)
    conn = main.get_db()
    before = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("events", "incidents", "health_tests")]
    conn.close()
    for _ in range(3):
        coverage(client)
    conn = main.get_db()
    after = [conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("events", "incidents", "health_tests")]
    conn.close()
    assert before == after


# ---------- partea agentului: self-testul real, cu monitorul real (inotify) ----------
@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="inotify există doar pe Linux (demo pe Kali)")
def test_agent_selftest_produces_all_four_event_types_with_real_monitor():
    from watchdog.observers import Observer

    from agent import monitor, selftest
    from agent.generator import HONEY_DIR

    selftest.ensure_file()
    events = []
    obs = Observer()
    obs.schedule(monitor.Handler(events.append), HONEY_DIR, recursive=False)
    obs.start()
    try:
        time.sleep(0.5)
        selftest.run_test("unit-test-1")
        time.sleep(1.0)
    finally:
        obs.stop()
        obs.join()
    got = {e["event_type"] for e in events}
    assert set(TYPES) <= got, got
    assert all(e["is_test"] is True and e["test_id"] == "unit-test-1" and e["document_id"] == "HS-TEST" for e in events)
    assert events[0]["event_type"] == "FILE_OPENED"  # primul pas: testul e confirmat repede
    import os
    assert os.path.exists(selftest.TEST_FILE) and not os.path.exists(selftest.MOVED_FILE)
    assert not os.path.exists(selftest.DELETE_FILE)


def test_agent_selftest_files_are_silent_outside_a_test():
    from agent import monitor, selftest

    events = []
    h = monitor.Handler(events.append)
    h._send("FILE_MODIFIED", selftest.TEST_FILE)
    h._send("FILE_DELETED", selftest.DELETE_FILE)
    assert events == []
