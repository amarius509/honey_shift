"""Teste pentru GET /api/incidents/{id}/report (Markdown și PDF)."""
import pytest
from fastapi.testclient import TestClient

import incident_report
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
    conn = main.get_db()
    conn.execute(
        "INSERT INTO documents (document_id, filename, department, path, sha256, agent_id, created_at) "
        "VALUES ('HS-001', 'Employee_Salaries.csv', 'HR', 'data/honeyfiles/Employee_Salaries.csv', ?, 'AGENT-001', '2026-12-06T09:00:00Z')",
        ("ab" * 32,),
    )
    conn.commit()
    conn.close()
    return TestClient(main.app, client=("127.0.0.1", 50000))


def post_event(client, event_id, event_type="FILE_OPENED", doc="HS-001", user="kali", process="cat",
               ts="2026-12-06T10:00:00Z", is_test=False, source="inotify+auditd"):
    r = client.post("/api/events", json={
        "event_id": event_id, "document_id": doc, "agent_id": "AGENT-001", "event_type": event_type,
        "source": source, "timestamp": ts, "process_name": process, "username": user,
        "is_test": is_test, "test_id": None,
    })
    assert r.status_code == 201, r.text


def first_incident(client):
    return client.get("/api/incidents").json()[0]["incident_id"]


def test_markdown_report_content(client):
    post_event(client, "e1", "FILE_OPENED", ts="2026-12-06T10:00:00Z")
    post_event(client, "e2", "FILE_MODIFIED", process="vim", ts="2026-12-06T10:00:05Z")
    iid = first_incident(client)
    r = client.get(f"/api/incidents/{iid}/report")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/markdown")
    assert f'filename="honeyshare-incident-{iid}.md"' in r.headers["content-disposition"]
    text = r.text
    assert f"# Raport incident #{iid}" in text
    assert "Employee_Salaries.csv" in text and ("ab" * 32) in text      # documentul și hash-ul lui
    assert "kali" in text and "vim" in text and "cat" in text             # utilizator și procese
    assert "FILE_OPENED" in text and "FILE_MODIFIED" in text              # cronologia
    assert "De ce acest scor" in text and "Incident nou" in text          # risk_factors
    assert "de completat" in text and "nu o notificare oficială" in text  # limite oneste
    assert text.index("2026-12-06T10:00:00Z") < text.index("2026-12-06T10:00:05Z")  # ordine cronologică


def test_explicit_md_equals_default_and_resolved_status_shown(client):
    post_event(client, "e1")
    iid = first_incident(client)
    client.post(f"/api/incidents/{iid}/resolve")
    default = client.get(f"/api/incidents/{iid}/report").text
    explicit = client.get(f"/api/incidents/{iid}/report?format=md").text
    assert "| Stare | resolved |" in default
    assert default.split("Generat la")[0] == explicit.split("Generat la")[0]


def test_pdf_report(client):
    post_event(client, "e1", process="cat")
    iid = first_incident(client)
    r = client.get(f"/api/incidents/{iid}/report?format=pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and len(r.content) > 1500
    assert f'filename="honeyshare-incident-{iid}.pdf"' in r.headers["content-disposition"]


def test_pdf_without_unicode_font_falls_back_to_ascii(client, monkeypatch):
    monkeypatch.setattr(incident_report, "_FONT_CANDIDATES", [])
    post_event(client, "e1")
    r = client.get(f"/api/incidents/{first_incident(client)}/report?format=pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


def test_hostile_text_is_escaped_in_md_and_pdf(client):
    evil = "<script>alert(1)</script> | <b>x</b>\n# injectat"
    post_event(client, "e1", user=evil, process=evil, source="canary_beacon")
    iid = first_incident(client)
    text = client.get(f"/api/incidents/{iid}/report").text
    assert "<script>" not in text and "<b>" not in text
    assert "\n# injectat" not in text                                       # nu poate crea titluri
    assert client.get(f"/api/incidents/{iid}/report?format=pdf").status_code == 200  # markup invalid nu strică PDF-ul


def test_test_events_excluded_and_empty_user_is_dash(client):
    post_event(client, "e1", user=None, process=None, source="inotify")
    post_event(client, "t1", doc="HS-TEST", is_test=True, user="tester", process="honeyhealth")
    iid = first_incident(client)
    text = client.get(f"/api/incidents/{iid}/report").text
    assert "tester" not in text and "honeyhealth" not in text
    assert "| Utilizatori observați | - |" in text


def test_unknown_document_and_legacy_incident(client):
    post_event(client, "e1", doc="HS-999")  # document care nu e în tabela documents
    text = client.get(f"/api/incidents/{first_incident(client)}/report").text
    assert "HS-999" in text
    conn = main.get_db()
    conn.execute("INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary) "
                 "VALUES ('BACKEND-GUARD', 85, 'high', 'open', 'x', 'x', 1, 'flood')")
    conn.commit()
    iid = conn.execute("SELECT MAX(incident_id) FROM incidents").fetchone()[0]
    conn.close()
    text = client.get(f"/api/incidents/{iid}/report").text
    assert "Niciun eveniment real asociat." in text and "Scor atribuit fără detalii" in text


def test_errors_use_contract_format(client):
    r = client.get("/api/incidents/999/report")
    assert r.status_code == 404 and r.json() == {"status": "error", "message": "Incident not found"}
    post_event(client, "e1")
    r = client.get(f"/api/incidents/{first_incident(client)}/report?format=docx")
    assert r.status_code == 400 and r.json()["status"] == "error"
