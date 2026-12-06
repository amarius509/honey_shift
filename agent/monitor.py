"""HoneyShare agent - monitor de fișiere (watchdog/inotify). Mod implicit: --dry-run (doar afișează JSON)."""
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from agent import auditd, guard, selftest
from agent.generator import HONEY_DIR, REGISTRY, load_registry

AGENT_ID = os.environ.get("AGENT_ID", "AGENT-001")


def now_iso():
    # format cerut de contract: ISO 8601 UTC cu 'Z'
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Handler(FileSystemEventHandler):
    def __init__(self, emit):
        self.emit = emit
        self.docs = {}
        self._mtime = None
        self._refresh()
        self.test_path = os.path.abspath(selftest.TEST_FILE)

    def _refresh(self):
        """Reîncarcă lista documentelor dacă .registry.json s-a schimbat (documente noi de la backend)."""
        try:
            mtime = os.path.getmtime(REGISTRY)
        except OSError:
            return
        if mtime != self._mtime:
            self._mtime = mtime
            self.docs = {os.path.abspath(d["path"]): d["document_id"] for d in load_registry()}

    def _send(self, event_type, path):
        self._refresh()
        path = os.path.abspath(path)
        is_test, test_id = False, None
        if path == self.test_path:  # fișierul dedicat self-test-ului
            test_id = selftest.current()
            if test_id is None or event_type != "FILE_OPENED":
                return  # în afara unui test, fișierul acesta nu generează evenimente
            doc_id, is_test = selftest.TEST_DOC_ID, True
        else:
            doc_id = self.docs.get(path)
            if doc_id is None or guard.is_quiet(path):  # necunoscut sau citire proprie a agentului
                return
        # HoneyFusion: inotify știe CE s-a întâmplat, auditd (dacă e activ) știe CINE.
        # Fără o înregistrare audit potrivită, câmpurile rămân null (nu inventăm nimic).
        who = None if is_test else auditd.lookup(path)
        # IP sursă: doar dacă accesul vine dintr-o sesiune remote (ex. SSH). Local sau necunoscut -> null.
        source_ip = auditd.remote_ip(who) if who else None
        self.emit({
            "event_id": str(uuid.uuid4()), "document_id": doc_id, "agent_id": AGENT_ID,
            "event_type": event_type, "source": "inotify+auditd" if who else "inotify",
            "timestamp": now_iso(),
            "process_name": who.process if who else None, "username": who.user if who else None,
            "is_test": is_test, "test_id": test_id, "source_ip": source_ip,
        })

    def on_modified(self, e):
        if not e.is_directory:
            self._send("FILE_MODIFIED", e.src_path)

    def on_deleted(self, e):
        if not e.is_directory:
            self._send("FILE_DELETED", e.src_path)

    def on_moved(self, e):
        if not e.is_directory:
            self._send("FILE_MOVED", e.src_path)

    def on_opened(self, e):
        if not e.is_directory:
            self._send("FILE_OPENED", e.src_path)


def run(emit):
    obs = Observer()
    obs.schedule(Handler(emit), HONEY_DIR, recursive=False)
    obs.start()
    print(f"[agent] monitorizez {HONEY_DIR} (Ctrl+C pentru oprire)", file=sys.stderr)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    obs.stop()
    obs.join()


if __name__ == "__main__":
    run(lambda ev: print(json.dumps(ev), flush=True))
