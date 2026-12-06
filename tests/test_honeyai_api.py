"""HoneyAI împreună cu backend-ul real (FastAPI TestClient, SQLite temporar, Ollama SIMULAT, fără rețea)."""
import os
import random
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import honeyai_api
import main
import risk_explain
from honeyai import config, runner
from honeyai.client import HttpApi
from honeyai.validator import validate_content

KEY = "test-honeyai-key"


def iso(delta=0):
    return (datetime.now(timezone.utc) + timedelta(seconds=delta)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))
    monkeypatch.setattr(main, "HONEYFILES_DIR", str(tmp_path / "honeyfiles"))
    monkeypatch.setattr(honeyai_api, "_schedule_sweep", lambda *a, **k: None)
    monkeypatch.setenv("HONEYAI_API_KEY", KEY)
    monkeypatch.setenv("HONEYAI_COMPANY_DOMAIN", "clinica-test.ro")
    monkeypatch.setenv("HONEYAI_DEPARTMENTS", "HR,Financiar,IT")
    monkeypatch.setenv("HONEYAI_LLM", "faker")
    main.init_db()
    risk_explain.ensure_schema(main.get_db)
    main.WATCHLIST.clear(); main.BANNED_IPS.clear(); main.REQUEST_HISTORY.clear()
    honeyai_api._llm_cache.update(at=0.0, value=None)
    return TestClient(main.app, client=("127.0.0.1", 50000))


def honeyai_api_for(client, key=KEY):
    return HttpApi("", key, session=client)


def settings(**over):
    s = config.load_settings(dict(os.environ, HONEYAI_VERIFY_TIMEOUT="0"))
    for k, v in over.items():
        setattr(s, k, v)
    return s


def post_doc(client, **over):
    body = {"name": "Salarii_HR_2025", "department": "HR", "file_type": "csv", "content": "id,name\n1,Ion\n",
            "origin": "honeyai", "trend_id": "payroll-hr", "trend_label": "Date salariale și HR",
            "trend_source": "Verizon DBIR · local:trends.json", "generator": "faker",
            "modified_at": "2025-06-01T10:20:30Z"}
    headers = over.pop("headers", {"X-HoneyAI-Key": KEY})
    body.update(over)
    return client.post("/api/documents", json=body, headers=headers)


def agent_reports(client, ok=True):
    """Imită agentul: raportează HoneyHealth pentru toate documentele active."""
    for d in client.get("/api/documents").json():
        client.post("/api/health/report", json={"agent_id": "AGENT-001", "document_id": d["document_id"],
                                                "file_exists": ok, "integrity_ok": ok, "timestamp": iso()})


# ---------- POST /api/documents (aditiv) ----------
def test_old_document_creation_unchanged(env):
    r = env.post("/api/documents", json={"name": "Employee_Salaries", "department": "HR", "file_type": "csv"})
    assert r.status_code == 201
    assert set(r.json()) == {"document_id", "filename", "department", "path", "sha256", "agent_id", "created_at"}
    docs = env.get("/api/documents").json()
    assert docs[0]["origin"] == "manual" and docs[0]["trend_id"] is None


def test_honeyai_document_written_with_metadata_and_mtime(env):
    r = post_doc(env)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["origin"] == "honeyai" and d["trend_id"] == "payroll-hr" and d["generator"] == "faker"
    path = os.path.join(main.HONEYFILES_DIR, d["filename"])
    assert open(path, encoding="utf-8").read() == "id,name\n1,Ion\n"
    assert datetime.fromtimestamp(os.path.getmtime(path), timezone.utc).year == 2025   # dată de modificare variată
    assert honeyai_api.calculate_sha256(path) == d["sha256"]
    listed = env.get("/api/documents").json()[0]
    assert listed["origin"] == "honeyai" and listed["trend_label"] == "Date salariale și HR"


@pytest.mark.parametrize("content,ext", [
    ("#!/bin/sh\nrm -rf /\n", "txt"),
    ("a,b\n=cmd|'/c calc'!A1,x\n", "csv"),
    ("mail=cineva@gmail.com\n", "txt"),
    ("x" * 30000, "txt"),
])
def test_backend_rejects_unsafe_content_even_with_valid_key(env, content, ext):
    r = post_doc(env, content=content, file_type=ext)
    assert r.status_code == 422 and "validator" in r.json()["message"]
    assert env.get("/api/documents").json() == []


def test_extra_types_need_content_and_honeyai_needs_content(env):
    assert env.post("/api/documents", json={"name": "x", "department": "IT", "file_type": "txt"}).status_code == 400
    assert post_doc(env, content=None).status_code == 400


def test_validator_accepts_company_domain_only_from_profile(env):
    ok = post_doc(env, name="a", file_type="txt", content="owner=ion@clinica-test.ro\n")
    assert ok.status_code == 201
    bad = post_doc(env, name="b", file_type="txt", content="owner=ion@alta-firma.ro\n")
    assert bad.status_code == 422


# ---------- cheia HoneyAI ----------
def test_key_scope_allows_only_documents_and_stats(env):
    h = {"X-HoneyAI-Key": KEY}
    for path in ("/api/documents", "/api/honeyai/touch-stats", "/api/honeyai/trends", "/api/honeyai/runs"):
        assert env.get(path, headers=h).status_code == 200, path
    # nu poate citi alerte/incidente/evenimente, nu poate rezolva, șterge sau porni teste
    for method, path in [("get", "/api/incidents"), ("get", "/api/events"), ("get", "/api/health"),
                         ("post", "/api/incidents/1/resolve"), ("post", "/api/health/test"),
                         ("get", "/api/agents"), ("post", "/api/honeyai/regenerate"), ("delete", "/api/documents/HS-001")]:
        r = getattr(env, method)(path, headers=h)
        assert r.status_code in (403, 405), (path, r.status_code)
        if r.status_code == 403:
            assert "doar crea documente" in r.json()["message"]


def test_wrong_or_unconfigured_key_is_rejected(env, monkeypatch):
    assert env.get("/api/documents", headers={"X-HoneyAI-Key": "gresita"}).status_code == 401
    monkeypatch.delenv("HONEYAI_API_KEY")
    assert env.get("/api/documents", headers={"X-HoneyAI-Key": KEY}).status_code == 401


def test_without_key_honeyai_writes_are_refused_when_key_configured(env):
    assert post_doc(env, headers={}).status_code == 401
    run = {"run_id": "r1", "trigger": "cli", "started_at": iso(), "finished_at": iso(), "status": "ok"}
    assert env.post("/api/honeyai/runs", json=run).status_code == 401
    assert env.post("/api/honeyai/retire", json={"document_id": "HS-001"}).status_code == 401


def test_dev_mode_without_configured_key_is_open(env, monkeypatch):
    monkeypatch.delenv("HONEYAI_API_KEY")
    assert post_doc(env, headers={}).status_code == 201


def test_existing_endpoints_still_open_without_key(env):
    assert env.get("/api/incidents").status_code == 200
    assert env.get("/api/health").status_code == 200


# ---------- retragere, health, stats ----------
def test_retire_hides_from_lists_health_stats_then_sweep_removes_file(env):
    d = post_doc(env).json()
    env.post("/api/health/report", json={"agent_id": "AGENT-001", "document_id": d["document_id"], "file_exists": True,
                                        "integrity_ok": True, "timestamp": iso()})
    assert env.get("/api/stats").json()["total_documents"] == 1
    r = env.post("/api/honeyai/retire", json={"document_id": d["document_id"], "reason": "test"}, headers={"X-HoneyAI-Key": KEY})
    assert r.status_code == 200
    assert env.get("/api/documents").json() == []
    assert env.get("/api/stats").json()["total_documents"] == 0
    assert env.get("/api/health").json()["documents"] == []
    assert env.get("/api/health/coverage").status_code == 200
    path = os.path.join(main.HONEYFILES_DIR, d["filename"])
    assert os.path.exists(path)                                   # încă în perioada de grație
    assert honeyai_api.sweep_retired(main.get_db, main.HONEYFILES_DIR, grace=3600) == 0
    assert honeyai_api.sweep_retired(main.get_db, main.HONEYFILES_DIR, grace=0) == 1
    assert not os.path.exists(path)
    assert honeyai_api.sweep_retired(main.get_db, main.HONEYFILES_DIR, grace=0) == 0
    # a doua retragere / document manual
    assert env.post("/api/honeyai/retire", json={"document_id": d["document_id"]}, headers={"X-HoneyAI-Key": KEY}).status_code == 409
    m = env.post("/api/documents", json={"name": "Manual", "department": "IT", "file_type": "csv"}).json()
    assert env.post("/api/honeyai/retire", json={"document_id": m["document_id"]}, headers={"X-HoneyAI-Key": KEY}).status_code == 404


def test_retired_document_keeps_incident_history(env):
    d = post_doc(env).json()
    env.post("/api/events", json={"event_id": "e1", "document_id": d["document_id"], "agent_id": "AGENT-001",
                                  "event_type": "FILE_MODIFIED", "source": "inotify", "timestamp": iso(), "is_test": False})
    env.post("/api/honeyai/retire", json={"document_id": d["document_id"]}, headers={"X-HoneyAI-Key": KEY})
    assert len(env.get("/api/incidents").json()) == 1
    assert len(env.get("/api/events").json()) == 1


# ---------- statistici de atingere ----------
def test_touch_stats_count_real_events_not_tests(env):
    a = post_doc(env, name="A", trend_id="payroll-hr").json()
    b = post_doc(env, name="B", trend_id="cloud-keys").json()
    for i, (doc, test) in enumerate([(a, False), (a, False), (a, True), (b, True)]):
        env.post("/api/events", json={"event_id": f"e{i}", "document_id": doc["document_id"], "agent_id": "AGENT-001",
                                      "event_type": "FILE_OPENED", "source": "inotify", "timestamp": iso(i),
                                      "is_test": test, "test_id": "T1" if test else None})
    s = env.get("/api/honeyai/touch-stats", headers={"X-HoneyAI-Key": KEY}).json()
    assert s["trends"]["payroll-hr"] == {"documents": 1, "touches": 2}
    assert s["trends"]["cloud-keys"] == {"documents": 1, "touches": 0}
    assert s["documents"][a["document_id"]]["touches"] == 2
    assert "incident" not in str(s).lower()


# ---------- verificare HoneyHealth ----------
def test_verify_states_and_never_opens_the_file(env, monkeypatch):
    d = post_doc(env).json()
    opened = []
    real_open = open
    target = os.path.join(main.HONEYFILES_DIR, d["filename"])

    def spy(path, *a, **k):
        if os.fspath(path) == target:
            opened.append(path)
        return real_open(path, *a, **k)
    with monkeypatch.context() as m:
        m.setattr("builtins.open", spy)
        v = env.get("/api/honeyai/verify", params={"ids": d["document_id"]}).json()[0]
        assert v["file_on_disk"] and v["agent_report"] == "UNKNOWN" and not v["verified"]
        agent_reports(env)
        assert env.get("/api/honeyai/verify", params={"ids": d["document_id"]}).json()[0]["verified"] is True
        assert opened == []      # o deschidere ar fi văzută de agent ca atingere (fals incident)
    agent_reports(env, ok=False)  # agentul raportează hash diferit
    v = env.get("/api/honeyai/verify", params={"ids": d["document_id"]}).json()[0]
    assert v["integrity"] == "FAILED" and v["verified"] is False


# ---------- ciclu complet (runner) ----------
def test_full_run_creates_traps_verifies_and_writes_audit_log(env):
    api = honeyai_api_for(env)
    s = settings(max_traps=5, verify_timeout=10)
    waits = []

    def fake_agent_sleep(_):  # agentul raportează între verificări (ca în realitate, la ~15 s)
        waits.append(1)
        agent_reports(env)

    rec = runner.run_rotation(api, s, trigger="cli", rng=random.Random(2), client=None, sleep=fake_agent_sleep, poll=0)
    created = [i for i in rec["items"] if i["action"] == "created"]
    assert rec["status"] == "ok" and len(created) == 5 and waits
    assert all(i["verification"] == "passed" and "HoneyHealth" in i["detail"] for i in created)
    assert rec["generator"] == "faker" and rec["trends_source"] == "local:trends.json"

    docs = env.get("/api/documents").json()
    assert len(docs) == 5 and all(d["origin"] == "honeyai" and d["trend_label"] and d["trend_source"] for d in docs)
    for d in docs:   # conținutul scris pe disc a trecut validarea
        text = open(os.path.join(main.HONEYFILES_DIR, d["filename"]), encoding="utf-8").read()
        validate_content(text, d["filename"].rsplit(".", 1)[1], ["clinica-test.ro"])

    runs = env.get("/api/honeyai/runs", headers={"X-HoneyAI-Key": KEY}).json()
    assert len(runs) == 1 and runs[0]["run_id"] == rec["run_id"] and runs[0]["trigger"] == "cli"
    assert len(runs[0]["items"]) == 5 and runs[0]["items"][0]["trend_source"]
    assert env.get("/api/health").json()["documents"] and len(env.get("/api/health").json()["documents"]) == 5


def test_second_run_rotates_30_percent_and_learns(env):
    api = honeyai_api_for(env)
    s = settings(max_traps=10, verify_timeout=0)
    runner.run_rotation(api, s, rng=random.Random(1), client=None, sleep=lambda _: None)
    first = env.get("/api/documents").json()
    assert len(first) == 10
    touched = first[0]
    env.post("/api/events", json={"event_id": "t1", "document_id": touched["document_id"], "agent_id": "AGENT-001",
                                  "event_type": "FILE_OPENED", "source": "inotify", "timestamp": iso(), "is_test": False})
    rec = runner.run_rotation(api, s, trigger="cron", rng=random.Random(2), client=None, sleep=lambda _: None)
    retired = [i for i in rec["items"] if i["action"] == "retired"]
    created = [i for i in rec["items"] if i["action"] == "created"]
    assert len(retired) == 3 and len(created) == 3
    assert touched["document_id"] not in [i["document_id"] for i in retired]       # cea atinsă rămâne
    after = env.get("/api/documents").json()
    assert len(after) == 10 and touched["document_id"] in [d["document_id"] for d in after]
    assert {r["document_id"] for r in retired}.isdisjoint({d["document_id"] for d in after})
    runs = env.get("/api/honeyai/runs").json()
    assert [r["trigger"] for r in runs] == ["cron", "cli"]                           # cel mai nou primul
    assert env.get("/api/honeyai/trends").json()["trends"]


def test_run_survives_backend_validation_failure_and_reports_it(env, monkeypatch):
    api = honeyai_api_for(env)
    monkeypatch.setenv("HONEYAI_COMPANY_DOMAIN", "alt-domeniu.ro")   # backend are alt profil decât runner-ul
    s = settings(max_traps=3, verify_timeout=0)
    s.profile.domain = "clinica-test.ro"
    rec = runner.run_rotation(api, s, rng=random.Random(4), client=None, sleep=lambda _: None)
    failed = [i for i in rec["items"] if i["action"] == "failed"]
    ok = [i for i in rec["items"] if i["action"] == "created"]
    assert rec["status"] in ("partial", "failed") and failed
    assert len(failed) + len(ok) == 3          # nu s-a oprit la prima eroare
    assert env.get("/api/honeyai/runs").json()[0]["status"] == rec["status"]


def test_runner_does_not_need_delete_or_alert_endpoints(env):
    """Cheia HoneyAI nu e folosită pe nimic în afara listei permise: un ciclu complet reușește cu ea."""
    rec = runner.run_rotation(honeyai_api_for(env), settings(max_traps=2, verify_timeout=0), rng=random.Random(1),
                              client=None, sleep=lambda _: None)
    assert rec["status"] == "ok"


# ---------- butonul „Regenerează acum” + status ----------
def test_regenerate_button_runs_in_background_and_logs_manual_trigger(env, monkeypatch):
    monkeypatch.setenv("HONEYAI_MAX_TRAPS", "4")
    monkeypatch.setenv("HONEYAI_VERIFY_TIMEOUT", "0")
    monkeypatch.setattr(honeyai_api, "_make_api", lambda request, s: honeyai_api_for(env, s.api_key))
    monkeypatch.setattr(honeyai_api, "_spawn", lambda target: target())      # sincron în test
    r = env.post("/api/honeyai/regenerate")
    assert r.status_code == 202 and r.json()["trigger"] == "manual"
    assert len(env.get("/api/documents").json()) == 4
    assert env.get("/api/honeyai/runs").json()[0]["trigger"] == "manual"
    assert env.get("/api/honeyai/status").json()["running"] is False


def test_regenerate_conflict_while_running(env, monkeypatch):
    monkeypatch.setattr(honeyai_api, "_spawn", lambda target: None)           # nu pornește nimic: rămâne „în curs”
    monkeypatch.setattr(honeyai_api, "_make_api", lambda request, s: None)
    assert env.post("/api/honeyai/regenerate").status_code == 202
    assert env.get("/api/honeyai/status").json()["running"] is True
    assert env.post("/api/honeyai/regenerate").status_code == 409
    honeyai_api._run_state.update(running=False, trigger=None, started_at=None)
    honeyai_api._run_lock.release()


def test_failed_job_is_logged(env, monkeypatch):
    class Boom:
        def get(self, *a, **k):
            raise RuntimeError("backend picat")
    honeyai_api._run_lock.acquire()
    honeyai_api._run_state.update(running=True, trigger="manual", started_at=iso())
    honeyai_api._job(main.get_db, Boom(), settings(), "manual")
    run = env.get("/api/honeyai/runs").json()[0]
    assert run["status"] == "failed" and "backend picat" in run["llm_detail"]
    assert honeyai_api._run_lock.acquire(blocking=False)       # lacătul a fost eliberat
    honeyai_api._run_lock.release()


def test_status_and_trends_endpoints(env):
    s = env.get("/api/honeyai/status").json()
    assert s["profile"]["domain"] == "clinica-test.ro" and s["llm"]["effective"] == "faker"
    assert s["key_required"] is True and "ANTHROPIC" not in str(s) and KEY not in str(s)
    t = env.get("/api/honeyai/trends").json()
    assert t["source"] == "local:trends.json" and t["trends"][0]["sources"] and t["references"]
