"""Un ciclu HoneyAI: trenduri -> rotire -> generare -> înregistrare (POST /api/documents) -> verificare -> jurnal.

Folosește DOAR endpoint-urile permise cheii HoneyAI: creare/listare documente, statistici de atingere,
verificare, retragere (soft) a capcanelor HoneyAI și scrierea jurnalului de audit. Nu poate citi alerte,
rezolva incidente sau șterge altceva.
"""
import logging
import random
import time
import uuid
from datetime import datetime, timezone

from honeyai import generator, llm, rotation
from honeyai import trends as trends_mod
from honeyai.client import ApiError
from honeyai.validator import ValidationError

log = logging.getLogger("honeyai.runner")


def _iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _verify(api, ids, timeout, poll, sleep, monotonic):
    """Așteaptă confirmarea HoneyHealth (agentul raportă la ~15 s). Întoarce {document_id: (stare, detaliu)}."""
    result = {i: ("pending", "încă neconfirmat de agent") for i in ids}
    if not ids:
        return result
    deadline = monotonic() + timeout
    while True:
        try:
            rows = api.get("/api/honeyai/verify", params={"ids": ",".join(ids)})
        except ApiError as e:
            return {i: ("pending", f"verificare indisponibilă: {e.message}") for i in ids}
        for r in rows:
            if not r["file_on_disk"]:
                result[r["document_id"]] = ("failed", "fișierul lipsește de pe disc")
            elif r["integrity"] == "FAILED" or r["agent_report"] == "MISSING":
                result[r["document_id"]] = ("failed", "agentul raportează fișier lipsă sau modificat (SHA-256 diferit)")
            elif r["verified"]:
                result[r["document_id"]] = ("passed", "fișier prezent, SHA-256 corect, confirmat de agent")
            else:
                result[r["document_id"]] = ("pending", "fișier prezent pe disc; agentul nu a confirmat încă")
        if all(v[0] != "pending" for v in result.values()) or monotonic() >= deadline:
            return result
        sleep(poll)


def run_rotation(api, settings, *, trigger="cli", rng=None, now=None, client="auto", sleep=time.sleep,
                 monotonic=time.monotonic, poll=2.0):
    """Rulează un ciclu și întoarce înregistrarea de audit (trimisă și la backend)."""
    rng = rng or random.Random()
    now = now or datetime.now(timezone.utc)
    profile = settings.profile
    started = _iso(now)
    items = []

    data = trends_mod.load(settings.trends_file)
    if client == "auto":
        client, llm_detail = llm.pick_client(settings)
    else:
        llm_detail = "client furnizat"
    log.info("trenduri: %d din %s; generator: %s", len(data["trends"]), data["source"],
             client.label if client else "faker")

    docs = api.get("/api/documents")
    active = [d for d in docs if d.get("origin") == "honeyai"]
    taken = {d["filename"].rsplit(".", 1)[0].lower() for d in docs}
    stats = api.get("/api/honeyai/touch-stats")
    plan = rotation.plan_rotation(active, stats, data["trends"], max_traps=settings.max_traps,
                                  fraction=settings.replace_fraction, rng=rng, now=now,
                                  min_age_days=settings.min_age_days)

    created = []
    for step in plan["create"]:
        trend = trends_mod.by_id(data, step["trend_id"])
        try:
            spec = generator.make_trap(trend, data, profile, client, rng, taken, now)
            doc = api.post("/api/documents", json={
                "name": spec.name, "department": spec.department, "file_type": spec.file_type,
                "content": spec.content, "modified_at": spec.modified_at, "origin": "honeyai",
                "trend_id": spec.trend_id, "trend_label": spec.trend_label, "trend_source": spec.trend_source,
                "generator": spec.generator,
            })
        except (ValidationError, ApiError) as e:
            items.append({"action": "failed", "trend_id": trend["id"], "trend_label": trend["label"],
                          "detail": f"{step['reason']}; eroare: {e}"})
            log.warning("capcană ratată (%s): %s", trend["id"], e)
            continue
        taken.add(doc["filename"].rsplit(".", 1)[0].lower())
        created.append(doc)
        items.append({"action": "created", "document_id": doc["document_id"], "filename": doc["filename"],
                      "trend_id": spec.trend_id, "trend_label": spec.trend_label, "trend_source": spec.trend_source,
                      "generator": spec.generator, "verification": "pending",
                      "detail": "; ".join([step["reason"]] + spec.notes)})

    # HoneyHealth: verificare imediată a capcanelor noi
    verdicts = _verify(api, [d["document_id"] for d in created], settings.verify_timeout, poll, sleep, monotonic)
    for it in items:
        if it["action"] == "created":
            state, detail = verdicts[it["document_id"]]
            it["verification"] = state
            it["detail"] += f"; HoneyHealth: {detail}"

    # retragerea vine DUPĂ crearea celor noi, ca acoperirea să nu scadă niciodată
    for step in plan["retire"]:
        doc = next(d for d in active if d["document_id"] == step["document_id"])
        try:
            api.post("/api/honeyai/retire", json={"document_id": doc["document_id"], "reason": step["reason"]})
            items.append({"action": "retired", "document_id": doc["document_id"], "filename": doc["filename"],
                          "trend_id": doc.get("trend_id"), "trend_label": doc.get("trend_label"),
                          "trend_source": doc.get("trend_source"), "generator": doc.get("generator"),
                          "verification": None, "detail": step["reason"]})
        except ApiError as e:
            items.append({"action": "failed", "document_id": doc["document_id"], "trend_id": doc.get("trend_id"),
                          "detail": f"retragere eșuată: {e.message}"})

    n_ok = sum(1 for i in items if i["action"] == "created")
    n_fail = sum(1 for i in items if i["action"] == "failed" or i.get("verification") == "failed")
    status = "failed" if (n_fail and not n_ok) else ("partial" if n_fail else "ok")
    record = {
        "run_id": str(uuid.uuid4()), "trigger": trigger, "started_at": started,
        "finished_at": _iso(datetime.now(timezone.utc)), "status": status,
        "generator": client.label if client else "faker", "llm_detail": llm_detail,
        "trends_source": data["source"], "trends": sorted({i["trend_id"] for i in items if i.get("trend_id")}),
        "items": items,
    }
    try:
        api.post("/api/honeyai/runs", json=record)
    except ApiError as e:
        log.error("nu pot salva jurnalul de audit: %s", e)
        record["audit_saved"] = False
    return record
