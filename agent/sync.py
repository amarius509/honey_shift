"""Sincronizează lista documentelor cu backend-ul (GET /api/documents)."""
import json
import logging
import os
import time

from agent import client
from agent.generator import HONEY_DIR, REGISTRY

log = logging.getLogger("honeyshare.sync")
SYNC_SECONDS = 30


def sync_documents():
    docs = client.get_documents()
    if docs is None:
        log.warning("nu pot citi documentele de la backend")
        return False
    registry = []
    for d in docs:
        if d.get("agent_id") not in (None, client.AGENT_ID):
            continue  # documentele altui agent nu ne privesc
        name = os.path.basename(d["filename"])  # folosim doar numele, nu o cale primită din rețea
        registry.append({"document_id": d["document_id"], "filename": name,
                         "department": d.get("department"), "sha256": d["sha256"],
                         "path": os.path.join(HONEY_DIR, name)})
    old = None
    if os.path.exists(REGISTRY):
        with open(REGISTRY, encoding="utf-8") as f:
            old = json.load(f)
    if old != registry:  # scriem doar dacă s-a schimbat ceva
        os.makedirs(HONEY_DIR, exist_ok=True)
        tmp = REGISTRY + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(registry, f, indent=2)
        os.replace(tmp, REGISTRY)
        log.info("documente sincronizate: %d", len(registry))
    return True


def loop():
    while True:
        try:
            sync_documents()
        except Exception:
            log.exception("sincronizarea a eșuat")
        time.sleep(SYNC_SECONDS)
