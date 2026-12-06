"""Teste pentru etichetele MITRE ATT&CK (mitre_attack.py + câmpul `mitre` din API și raport)."""
import pytest
from fastapi.testclient import TestClient

import main
import mitre_attack as ma
import risk_explain


# ---------------------------------------------------------------- funcții pure
def ids(refs):
    return {r["id"] if isinstance(r, dict) else r for r in refs}


def ev(event_type="FILE_OPENED", process=None, user=None, source="inotify", source_ip=None, doc="HS-001", is_test=False):
    return {"event_type": event_type, "process_name": process, "username": user, "source": source,
            "source_ip": source_ip, "document_id": doc, "is_test": is_test}


def test_catalog_is_consistent_and_urls_are_correct():
    for tid in ma._TECHNIQUES:
        ref = ma.technique_ref(tid)
        assert ref["tactic_id"] in ma.TACTIC_ORDER and ref["name"] and ref["tactic"]
    assert ma.technique_ref("T1005")["url"] == "https://attack.mitre.org/techniques/T1005/"
    assert ma.technique_ref("T1560.001")["url"] == "https://attack.mitre.org/techniques/T1560/001/"
    assert ma.tactic_url("TA0009") == "https://attack.mitre.org/tactics/TA0009/"
    # toate tehnicile folosite de reguli există în catalog
    used = {t for ts in ma.EVENT_TECHNIQUES.values() for t in ts} | {t for _, ts in ma.PROCESS_RULES for t in ts}
    assert used | {"T1021.004", "T1078", "T1486", *ma.FLOOD_TECHNIQUES} <= set(ma._TECHNIQUES)


@pytest.mark.parametrize("event_type,expected", [
    ("FILE_OPENED", {"T1083", "T1005"}),
    ("FILE_READ", {"T1083", "T1005"}),
    ("FILE_MODIFIED", {"T1565.001"}),
    ("FILE_DELETED", {"T1485", "T1070.004"}),
    ("FILE_MOVED", {"T1074.001"}),
])
def test_event_type_mapping(event_type, expected):
    assert set(ma.event_techniques(event_type)) == expected


@pytest.mark.parametrize("process,expected", [
    ("tar", {"T1560.001"}), ("zip", {"T1560.001"}), ("7z", {"T1560.001"}),
    ("scp", {"T1048"}), ("rsync", {"T1048"}),
    ("curl", {"T1041"}), ("wget", {"T1041"}), ("nc", {"T1041"}),
    ("python3", {"T1059.006"}), ("python3.11", {"T1059.006"}),
    ("powershell.exe", {"T1059.001"}),
    ("curl/8.4.0", {"T1041"}),               # User-Agent de la pixelul canary
    ("sync", set()), ("cat", set()), ("vim", set()), (None, set()), ("", set()),
    ("Mozilla/5.0 (X11; Linux x86_64) Firefox/120", set()),
])
def test_process_mapping(process, expected):
    assert set(ma.process_techniques(process)) == expected


def test_incident_techniques_with_evidence_and_ssh():
    events = [ev("FILE_OPENED", process="tar", user="root", source="inotify+auditd", source_ip="10.0.0.5"),
              ev("FILE_OPENED", process="cat", is_test=True)]
    found = ma.incident_techniques({"agent_id": "AGENT-001"}, events)
    assert set(found) == {"T1083", "T1005", "T1560.001", "T1021.004", "T1078"}
    assert "sesiune SSH de la 10.0.0.5 (auditd)" in found["T1021.004"]


def test_ssh_needs_auditd_source_not_canary_beacon():
    found = ma.incident_techniques({}, [ev("FILE_OPENED", source="canary_beacon", source_ip="203.0.113.7")])
    assert "T1021.004" not in found


def test_mass_modification_looks_like_ransomware_only_above_threshold():
    below = [ev("FILE_MODIFIED")] * (ma.MASS_MODIFY_THRESHOLD - 1)
    assert "T1486" not in ma.incident_techniques({}, below)
    assert "T1486" in ma.incident_techniques({}, below + [ev("FILE_MODIFIED")])
    # evenimentele de test nu contează
    assert "T1486" not in ma.incident_techniques({}, [ev("FILE_MODIFIED", is_test=True)] * 10)


def test_flood_incident():
    inc = {"agent_id": "BACKEND-GUARD", "source_ip": "198.51.100.9", "risk_factors": [
        {"code": "UNEXPLAINED", "description": "x", "points": 85, "details": []}]}
    m = ma.build(inc, [])
    assert {t["id"] for t in m["techniques"]} == {"T1110", "T1499"}
    assert ids(m["factors"][0]["techniques"]) == {"T1110", "T1499"}
    assert [c["tactic"] for c in m["attack_chain"]] == ["Credential Access", "Impact"]


def test_attack_chain_is_ordered_like_the_matrix():
    chain = ma.attack_chain(["T1485", "T1041", "T1083", "T1005", "T1021.004"])
    assert [c["tactic"] for c in chain] == ["Discovery", "Lateral Movement", "Collection", "Exfiltration", "Impact"]
    assert chain[2]["technique_ids"] == ["T1005"]


def test_detail_mapping_matches_soar_texts():
    assert set(ma.detail_techniques("+20p: Deschidere document-capcană (posibilă recunoaștere)")) == {"T1083", "T1005"}
    assert set(ma.detail_techniques("+55p: Ștergere document-capcană (posibilă acoperire a urmelor)")) == {"T1485", "T1070.004"}
    assert set(ma.detail_techniques("+25p: Proces asociat cu automatizare sau exfiltrare ('tar')")) == {"T1560.001"}
    assert set(ma.detail_techniques("+15p: Acces cu privilegii ridicate (user: 'root')")) == {"T1078"}
    assert ma.detail_techniques("+15p: Accesare în afara orelor de program (ora 23:00)") == []
    assert ma.detail_techniques("+10p: Proces non-standard ('vim')") == []
    assert ma.detail_techniques(None) == []


def test_build_without_events_is_empty_but_valid():
    m = ma.build({"risk_factors": []}, [])
    assert m["indicative"] is True and "orientativ" in m["note"].lower()
    assert m["techniques"] == [] and m["attack_chain"] == [] and m["chain_summary"] == "" and m["factors"] == []


def test_evidence_is_capped():
    events = [ev("FILE_OPENED", doc=f"HS-{i:03d}") for i in range(9)]
    t = {x["id"]: x for x in ma.build({"risk_factors": []}, events)["techniques"]}["T1005"]
    assert len(t["evidence"]) == 6 and t["evidence"][-1] == "+4 altele"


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


def post_event(client, event_id, event_type="FILE_OPENED", doc="HS-001", user="kali", process="cat",
               ts="2026-12-06T10:00:00Z", is_test=False, source="inotify+auditd"):
    r = client.post("/api/events", json={
        "event_id": event_id, "document_id": doc, "agent_id": "AGENT-001", "event_type": event_type,
        "source": source, "timestamp": ts, "process_name": process, "username": user,
        "is_test": is_test, "test_id": None,
    })
    assert r.status_code == 201, r.text


def first_detail(client):
    iid = client.get("/api/incidents").json()[0]["incident_id"]
    return client.get(f"/api/incidents/{iid}").json()


def test_detail_has_mitre_and_risk_factors_unchanged(client):
    post_event(client, "e1", "FILE_OPENED", process="tar", user="root", ts="2026-12-06T23:00:00Z")
    post_event(client, "e2", "FILE_DELETED", process="rm", user="root", ts="2026-12-06T23:00:05Z")
    detail = first_detail(client)
    m = detail["mitre"]
    assert {"T1083", "T1005", "T1560.001", "T1485", "T1070.004", "T1078"} <= ids(m["techniques"])
    assert m["indicative"] is True and m["note"]
    assert m["chain_summary"] == " → ".join(c["tactic"] for c in m["attack_chain"])
    for t in m["techniques"]:
        assert t["url"].startswith("https://attack.mitre.org/techniques/") and t["evidence"] is not None
    # risk_factors rămâne exact ca înainte: suma = scor, fără chei noi
    assert sum(f["points"] for f in detail["risk_factors"]) == detail["risk_score"]
    for f in detail["risk_factors"]:
        assert set(f) == {"code", "description", "points", "details"}
    # lista de incidente nu are `mitre`
    assert "mitre" not in client.get("/api/incidents").json()[0]


def test_factors_are_aligned_with_risk_factors(client):
    post_event(client, "e1", "FILE_OPENED", process="curl", user="root", ts="2026-12-06T23:00:00Z")
    post_event(client, "e2", "FILE_MODIFIED", process="curl", user="root", ts="2026-12-06T23:00:05Z")
    detail = first_detail(client)
    factors, mitre_factors = detail["risk_factors"], detail["mitre"]["factors"]
    assert len(factors) == len(mitre_factors)
    for i, (f, mf) in enumerate(zip(factors, mitre_factors)):
        assert mf["index"] == i and mf["code"] == f["code"]
        assert len(mf["details"]) == len(f["details"])
    # primul factor: incident nou creat de FILE_OPENED
    assert ids(mitre_factors[0]["techniques"]) == {"T1083", "T1005"}
    # al doilea factor de corelare: FILE_MODIFIED
    corr = [mf for f, mf in zip(factors, mitre_factors) if f["code"] == "EVENT_CORRELATION"]
    assert any("T1565.001" in ids(mf["techniques"]) for mf in corr)
    # factorii SOAR: procesul curl și contul root apar pe rândurile lor, nu pe toate
    soar = [(f, mf) for f, mf in zip(factors, mitre_factors) if f["code"] == "SOAR_ANALYSIS"]
    for f, mf in soar:
        for text, row in zip(f["details"], mf["details"]):
            if "exfiltrare ('curl')" in text:
                assert ids(row) == {"T1041"}
            if "privilegii ridicate" in text:
                assert ids(row) == {"T1078"}
            if "afara orelor" in text:
                assert row == []
        assert ids(mf["techniques"]) == {t["id"] for row in mf["details"] for t in row}
    # tehnicile factorilor apar și în lista incidentului
    all_ids = ids(detail["mitre"]["techniques"])
    for mf in mitre_factors:
        assert ids(mf["techniques"]) <= all_ids


def test_test_events_do_not_produce_labels(client):
    post_event(client, "t1", "FILE_DELETED", process="tar", is_test=True)
    assert client.get("/api/incidents").json() == []


def test_flood_incident_over_api(client):
    conn = main.get_db()
    conn.execute(
        "INSERT INTO incidents (agent_id, risk_score, severity, status, first_seen, last_seen, event_count, summary, source_ip) "
        "VALUES ('BACKEND-GUARD', 85, 'high', 'open', '2026-12-06T10:00:00Z', '2026-12-06T10:00:00Z', 1, 'flood', '198.51.100.9')")
    conn.commit()
    conn.close()
    detail = first_detail(client)
    assert ids(detail["mitre"]["techniques"]) == {"T1110", "T1499"}
    assert ids(detail["mitre"]["factors"][0]["techniques"]) == {"T1110", "T1499"}
    assert detail["mitre"]["chain_summary"] == "Credential Access → Impact"


# ---------------------------------------------------------------- raport
def test_markdown_and_pdf_report_include_mitre(client):
    post_event(client, "e1", "FILE_OPENED", process="tar", user="kali")
    iid = client.get("/api/incidents").json()[0]["incident_id"]
    md = client.get(f"/api/incidents/{iid}/report").text
    assert "## 2.1 Tehnici MITRE ATT&CK (orientativ)" in md
    assert "[T1560.001](https://attack.mitre.org/techniques/T1560/001/)" in md
    assert "Lanț de atac (orientativ): Discovery → Collection" in md
    assert "## 3. Recomandare de răspuns" in md  # numerotarea celorlalte secțiuni nu s-a schimbat
    pdf = client.get(f"/api/incidents/{iid}/report?format=pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


def test_report_escapes_untrusted_evidence(client):
    post_event(client, "e1", "FILE_OPENED", process="tar | <script>alert(1)</script>")
    iid = client.get("/api/incidents").json()[0]["incident_id"]
    md = client.get(f"/api/incidents/{iid}/report").text
    assert "<script>" not in md
    assert client.get(f"/api/incidents/{iid}/report?format=pdf").status_code == 200
