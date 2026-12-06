"""HoneyShare backend - modulul HoneyAI (capcane adaptive după trenduri). Vezi docs/HONEYAI.md și API_CONTRACT secțiunea 20.

Cod separat de main.py (ca user_history.py / coverage_proof.py). Tot ce e aici este ADITIV:
  * tabele noi: honeyai_documents (metadate trend/generator/status), honeyai_runs, honeyai_run_items;
    tabela `documents` rămâne neschimbată;
  * endpoint-uri noi /api/honeyai/*; câmpuri opționale noi la POST /api/documents (content, trend_*, ...);
  * cheia HoneyAI (antet X-HoneyAI-Key): dacă e prezentată, permite DOAR lista din SCOPE_ALLOWED.
"""
import hmac
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)  # uvicorn pornește din backend/, deci pachetul honeyai/ trebuie adăugat

from generators import calculate_sha256  # noqa: E402
from honeyai import config as hconfig  # noqa: E402
from honeyai import trends as trends_mod  # noqa: E402
from honeyai.validator import ValidationError, validate_content  # noqa: E402

hconfig.load_dotenv_if_present()

# Ce poate face un client care prezintă cheia HoneyAI (și NIMIC altceva): creează documente, citește
# documente/statistici de atingere/trenduri/jurnal, scrie jurnalul de audit, retrage capcane HoneyAI.
SCOPE_ALLOWED = {
    ("POST", "/api/documents"), ("GET", "/api/documents"),
    ("GET", "/api/honeyai/touch-stats"), ("GET", "/api/honeyai/verify"),
    ("GET", "/api/honeyai/trends"), ("GET", "/api/honeyai/runs"),
    ("POST", "/api/honeyai/runs"), ("POST", "/api/honeyai/retire"), ("GET", "/api/ping"),
}
RETIRE_GRACE_SECONDS = int(os.environ.get("HONEYAI_RETIRE_GRACE", "30"))  # agentul sincronizează la ~10 s
EXTRA_TYPES = {"txt", "json"}  # tipuri permise doar împreună cu `content`

# Capcanele retrase nu mai apar în liste/health/stats (rândurile rămân, pentru istoricul incidentelor)
NOT_RETIRED = "document_id NOT IN (SELECT document_id FROM honeyai_documents WHERE status = 'retired')"

_run_lock = threading.Lock()
_run_state = {"running": False, "trigger": None, "started_at": None}
_llm_cache = {"at": 0.0, "value": None}


def utc_now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def ensure_schema(get_db):
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS honeyai_documents (
            document_id TEXT PRIMARY KEY,
            trend_id TEXT,
            trend_label TEXT,
            trend_source TEXT,
            generator TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            retired_at TEXT,
            retire_reason TEXT,
            file_removed INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS honeyai_runs (
            run_id TEXT PRIMARY KEY,
            trigger TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT NOT NULL,
            status TEXT NOT NULL,
            generator TEXT,
            llm_detail TEXT,
            trends_source TEXT,
            trends TEXT
        );
        CREATE TABLE IF NOT EXISTS honeyai_run_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            action TEXT NOT NULL,
            document_id TEXT,
            filename TEXT,
            trend_id TEXT,
            trend_label TEXT,
            trend_source TEXT,
            generator TEXT,
            verification TEXT,
            detail TEXT
        );
    """)
    conn.commit()
    conn.close()


# ---------- cheia HoneyAI ----------
def configured_key():
    return os.environ.get("HONEYAI_API_KEY", "").strip()


def install_scope_middleware(app):
    @app.middleware("http")
    async def honeyai_scope(request: Request, call_next):
        given = request.headers.get("x-honeyai-key")
        if given is None:
            return await call_next(request)
        expected = configured_key()
        if not expected or not hmac.compare_digest(given.encode(), expected.encode()):
            return JSONResponse(status_code=401, content={"status": "error", "message": "Cheie HoneyAI invalidă."})
        if (request.method, request.url.path) not in SCOPE_ALLOWED:
            return JSONResponse(status_code=403, content={
                "status": "error",
                "message": "Cheia HoneyAI poate doar crea documente și citi statistici de atingere."})
        request.state.honeyai_key = True
        return await call_next(request)


def key_ok(request: Request):
    """Dacă HONEYAI_API_KEY e setată, scrierile HoneyAI cer cheia; fără cheie configurată (dev) sunt deschise."""
    return (not configured_key()) or bool(getattr(request.state, "honeyai_key", False))


# ---------- documente ----------
def allowed_domains():
    return [hconfig.load_settings().profile.domain]


def check_custom_content(content, ext):
    try:
        validate_content(content, ext, allowed_domains=allowed_domains())
    except ValidationError as e:
        raise HTTPException(status_code=422, detail=f"Conținut respins de validator: {e}")


def write_custom_file(abs_path, content, modified_at):
    os.makedirs(os.path.dirname(abs_path), exist_ok=True)
    with open(abs_path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    sha = calculate_sha256(abs_path)  # hash calculat ÎNAINTE de a schimba data modificării
    if modified_at:
        try:
            ts = _parse(modified_at).timestamp()
            os.utime(abs_path, (ts, ts))
        except ValueError:
            pass
    return sha


def register_document(conn, doc_id, payload):
    conn.execute(
        "INSERT OR REPLACE INTO honeyai_documents (document_id, trend_id, trend_label, trend_source, generator, status) "
        "VALUES (?, ?, ?, ?, ?, 'active')",
        (doc_id, payload.trend_id, payload.trend_label, payload.trend_source, payload.generator),
    )


def list_documents_enriched(conn):
    rows = conn.execute(f"""
        SELECT d.*, CASE WHEN h.document_id IS NULL THEN 'manual' ELSE 'honeyai' END AS origin,
               h.trend_id, h.trend_label, h.trend_source, h.generator
        FROM documents d LEFT JOIN honeyai_documents h ON h.document_id = d.document_id
        WHERE COALESCE(h.status, 'active') = 'active'
        ORDER BY d.created_at DESC
    """).fetchall()
    return [dict(r) for r in rows]


def sweep_retired(get_db, honeyfiles_dir, grace=None, now=None):
    """Șterge de pe disc fișierele capcanelor retrase, după o perioadă de grație (ca agentul să le fi scos
    din registru și ștergerea să nu devină alertă). Întoarce numărul de fișiere șterse."""
    grace = RETIRE_GRACE_SECONDS if grace is None else grace
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(seconds=grace)
    removed = 0
    conn = get_db()
    rows = conn.execute("""SELECT h.document_id, h.retired_at, d.filename FROM honeyai_documents h
                           JOIN documents d ON d.document_id = h.document_id
                           WHERE h.status = 'retired' AND h.file_removed = 0""").fetchall()
    for r in rows:
        if r["retired_at"] and _parse(r["retired_at"]) <= cutoff:
            path = os.path.join(honeyfiles_dir, os.path.basename(r["filename"]))
            try:
                if os.path.exists(path):
                    os.remove(path)
                    removed += 1
                conn.execute("UPDATE honeyai_documents SET file_removed = 1 WHERE document_id = ?", (r["document_id"],))
            except OSError:
                pass
    conn.commit()
    conn.close()
    return removed


def _schedule_sweep(get_db, get_dir):
    t = threading.Timer(RETIRE_GRACE_SECONDS + 1, lambda: sweep_retired(get_db, get_dir()))
    t.daemon = True
    t.start()


# ---------- modele ----------
class RunItem(BaseModel):
    action: str
    document_id: Optional[str] = None
    filename: Optional[str] = None
    trend_id: Optional[str] = None
    trend_label: Optional[str] = None
    trend_source: Optional[str] = None
    generator: Optional[str] = None
    verification: Optional[str] = None
    detail: Optional[str] = None


class RunRecord(BaseModel):
    run_id: str
    trigger: str
    started_at: str
    finished_at: str
    status: str
    generator: Optional[str] = None
    llm_detail: Optional[str] = None
    trends_source: Optional[str] = None
    trends: List[str] = []
    items: List[RunItem] = []


class RetireRequest(BaseModel):
    document_id: str
    reason: Optional[str] = None


def save_run(get_db, rec: RunRecord):
    conn = get_db()
    conn.execute(
        "INSERT OR REPLACE INTO honeyai_runs (run_id, trigger, started_at, finished_at, status, generator, llm_detail, "
        "trends_source, trends) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (rec.run_id, rec.trigger, rec.started_at, rec.finished_at, rec.status, rec.generator, rec.llm_detail,
         rec.trends_source, json.dumps(rec.trends)))
    conn.execute("DELETE FROM honeyai_run_items WHERE run_id = ?", (rec.run_id,))
    for it in rec.items:
        conn.execute(
            "INSERT INTO honeyai_run_items (run_id, action, document_id, filename, trend_id, trend_label, trend_source, "
            "generator, verification, detail) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (rec.run_id, it.action, it.document_id, it.filename, it.trend_id, it.trend_label, it.trend_source,
             it.generator, it.verification, it.detail))
    conn.commit()
    conn.close()


def _runs(conn, limit):
    out = []
    for r in conn.execute("SELECT * FROM honeyai_runs ORDER BY started_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall():
        run = dict(r)
        run["trends"] = json.loads(run["trends"] or "[]")
        run["items"] = [dict(i) for i in conn.execute(
            "SELECT action, document_id, filename, trend_id, trend_label, trend_source, generator, verification, detail "
            "FROM honeyai_run_items WHERE run_id = ? ORDER BY id", (run["run_id"],)).fetchall()]
        out.append(run)
    return out


# ---------- job de regenerare (butonul din dashboard) ----------
def _make_api(request: Request, settings):
    from honeyai.client import HttpApi
    port = request.url.port or 80
    return HttpApi(f"http://127.0.0.1:{port}", settings.api_key)


def _spawn(target):
    threading.Thread(target=target, daemon=True).start()


def _job(get_db, api, settings, trigger):
    from honeyai.runner import run_rotation
    try:
        run_rotation(api, settings, trigger=trigger)
    except Exception as e:  # jurnalul trebuie să arate și eșecurile
        now = utc_now_iso()
        save_run(get_db, RunRecord(
            run_id=str(uuid.uuid4()), trigger=trigger, started_at=_run_state["started_at"] or now, finished_at=now,
            status="failed", generator=None, llm_detail=f"eroare: {e.__class__.__name__}: {e}"[:300],
            trends_source=None, trends=[], items=[RunItem(action="failed", detail=str(e)[:300])]))
    finally:
        _run_state.update(running=False, trigger=None, started_at=None)
        _run_lock.release()


def _llm_status(settings):
    """Starea AI-ului local (cache 10 s, ca polling-ul de 2 s din dashboard să nu lovească Ollama la fiecare tick)."""
    if time.monotonic() - _llm_cache["at"] < 10 and _llm_cache["value"] is not None:
        return _llm_cache["value"]
    from honeyai import llm
    ollama = llm.OllamaClient(settings.ollama_url, settings.ollama_model)
    ok, detail = ollama.available() if settings.llm in ("auto", "ollama") else (False, f"HONEYAI_LLM={settings.llm}")
    value = {"mode": settings.llm, "ollama": {"available": ok, "model": settings.ollama_model, "detail": detail},
             "anthropic_configured": bool(settings.anthropic_key),
             "effective": f"ollama:{settings.ollama_model}" if ok and settings.llm in ("auto", "ollama")
             else ("anthropic" if settings.anthropic_key and settings.llm in ("auto", "anthropic") else "faker")}
    _llm_cache.update(at=time.monotonic(), value=value)
    return value


def create_router(get_db, get_honeyfiles_dir):
    router = APIRouter()
    ensure_schema(get_db)
    sweep_retired(get_db, get_honeyfiles_dir())

    @router.get("/api/honeyai/trends")
    def honeyai_trends():
        settings = hconfig.load_settings()
        try:
            data = trends_mod.load(settings.trends_file)
        except trends_mod.TrendsError as e:
            raise HTTPException(status_code=500, detail=str(e))
        conn = get_db()
        per = {r["trend_id"]: dict(r) for r in conn.execute("""
            SELECT h.trend_id, SUM(h.status = 'active') AS active_documents,
                   COUNT(e.event_id) AS touches
            FROM honeyai_documents h LEFT JOIN events e ON e.document_id = h.document_id AND e.is_test = 0
            GROUP BY h.trend_id""").fetchall()}
        conn.close()
        trends = []
        for t in data["trends"]:
            p = per.get(t["id"], {})
            trends.append({"id": t["id"], "label": t["label"], "description": t["description"], "sources": t["sources"],
                           "weight": t["weight"], "active_documents": int(p.get("active_documents") or 0),
                           "touches": int(p.get("touches") or 0)})
        return {"source": data["source"], "reviewed": data.get("reviewed"), "note": data.get("note"),
                "references": data["references"], "trends": trends}

    @router.get("/api/honeyai/status")
    def honeyai_status():
        settings = hconfig.load_settings()
        sweep_retired(get_db, get_honeyfiles_dir())
        conn = get_db()
        active = conn.execute("SELECT COUNT(*) FROM honeyai_documents WHERE status = 'active'").fetchone()[0]
        conn.close()
        p = settings.profile
        return {"llm": _llm_status(settings), "running": _run_state["running"], "running_trigger": _run_state["trigger"],
                "profile": {"company": p.company, "domain": p.domain, "departments": p.departments, "sector": p.sector},
                "active_traps": active, "max_traps": settings.max_traps, "replace_fraction": settings.replace_fraction,
                "key_required": bool(configured_key())}

    @router.get("/api/honeyai/touch-stats")
    def touch_stats():
        """Atingeri REALE (is_test = 0) ale capcanelor HoneyAI. Nu expune alerte sau incidente."""
        conn = get_db()
        docs = {}
        for r in conn.execute("""
            SELECT h.document_id, h.trend_id, h.status, COUNT(e.event_id) AS touches, MAX(e.timestamp) AS last_touch
            FROM honeyai_documents h LEFT JOIN events e ON e.document_id = h.document_id AND e.is_test = 0
            GROUP BY h.document_id""").fetchall():
            docs[r["document_id"]] = {"trend_id": r["trend_id"], "status": r["status"],
                                      "touches": r["touches"], "last_touch": r["last_touch"]}
        trends = {}
        for d in docs.values():
            t = trends.setdefault(d["trend_id"], {"documents": 0, "touches": 0})
            t["documents"] += 1
            t["touches"] += d["touches"]
        conn.close()
        return {"trends": trends, "documents": {k: v for k, v in docs.items() if v["status"] == "active"}}

    @router.get("/api/honeyai/verify")
    def verify(ids: str = Query(...)):
        """HoneyHealth pentru capcane noi: fișierul există pe disc (doar stat, NU îl deschidem: o deschidere ar
        fi detectată de agent ca atingere) + ultimul raport al agentului (prezență și SHA-256 verificat de el)."""
        out = []
        conn = get_db()
        for doc_id in [i.strip() for i in ids.split(",") if i.strip()][:50]:
            d = conn.execute("SELECT * FROM documents WHERE document_id = ?", (doc_id,)).fetchone()
            if not d:
                continue
            path = os.path.join(get_honeyfiles_dir(), os.path.basename(d["filename"]))
            on_disk = os.path.isfile(path)
            rep = conn.execute("SELECT * FROM health_reports WHERE document_id = ? ORDER BY id DESC LIMIT 1",
                               (doc_id,)).fetchone()
            agent = "UNKNOWN" if not rep else ("PRESENT" if rep["file_exists"] else "MISSING")
            integ = "UNVERIFIED" if not rep else ("PASSED" if rep["integrity_ok"] else "FAILED")
            out.append({"document_id": doc_id, "file_on_disk": on_disk, "sha256_recorded": bool(d["sha256"]),
                        "agent_report": agent, "integrity": integ,
                        "verified": bool(on_disk and agent == "PRESENT" and integ == "PASSED")})
        conn.close()
        return out

    @router.get("/api/honeyai/runs")
    def list_runs(limit: int = Query(20, ge=1, le=100)):
        conn = get_db()
        runs = _runs(conn, limit)
        conn.close()
        return runs

    @router.post("/api/honeyai/runs", status_code=201)
    def post_run(rec: RunRecord, request: Request):
        if not key_ok(request):
            raise HTTPException(status_code=401, detail="Scrierea jurnalului HoneyAI cere cheia HoneyAI.")
        save_run(get_db, rec)
        return {"run_id": rec.run_id, "status": rec.status}

    @router.post("/api/honeyai/retire")
    def retire(req: RetireRequest, request: Request):
        """Retragere SOFT: capcana HoneyAI dispare din liste/health, fișierul se șterge după perioada de grație.
        Funcționează doar pe capcane create de HoneyAI; incidentele existente rămân."""
        if not key_ok(request):
            raise HTTPException(status_code=401, detail="Retragerea cere cheia HoneyAI.")
        conn = get_db()
        row = conn.execute("SELECT status FROM honeyai_documents WHERE document_id = ?", (req.document_id,)).fetchone()
        if not row:
            conn.close()
            raise HTTPException(status_code=404, detail="Nu e o capcană HoneyAI.")
        if row["status"] == "retired":
            conn.close()
            raise HTTPException(status_code=409, detail="Capcana este deja retrasă.")
        conn.execute("UPDATE honeyai_documents SET status = 'retired', retired_at = ?, retire_reason = ? "
                     "WHERE document_id = ?", (utc_now_iso(), (req.reason or "")[:300], req.document_id))
        conn.commit()
        conn.close()
        _schedule_sweep(get_db, get_honeyfiles_dir)
        return {"document_id": req.document_id, "status": "retired", "file_removed_after_seconds": RETIRE_GRACE_SECONDS}

    @router.post("/api/honeyai/regenerate", status_code=202)
    def regenerate(request: Request):
        """Butonul „Regenerează acum”: pornește un ciclu în fundal (trigger=manual). 409 dacă rulează deja."""
        if not _run_lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="O rulare HoneyAI este deja în curs.")
        settings = hconfig.load_settings()
        _run_state.update(running=True, trigger="manual", started_at=utc_now_iso())
        try:
            api = _make_api(request, settings)
            _spawn(lambda: _job(get_db, api, settings, "manual"))
        except Exception:
            _run_state.update(running=False, trigger=None, started_at=None)
            _run_lock.release()
            raise
        return {"status": "started", "trigger": "manual", "started_at": _run_state["started_at"]}

    return router
