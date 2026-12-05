"""HoneyShare agent - monitor de fișiere (watchdog/inotify). Deocamdată doar afișează JSON (dry-run)."""
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from agent.generator import HONEY_DIR, load_registry

AGENT_ID = os.environ.get("AGENT_ID", "AGENT-001")


def now_iso():
    # format cerut de contract: ISO 8601 UTC cu 'Z'
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Handler(FileSystemEventHandler):
    def __init__(self, emit):
        self.emit = emit
        self.docs = {os.path.abspath(d["path"]): d["document_id"] for d in load_registry()}

    def _send(self, event_type, path):
        doc_id = self.docs.get(os.path.abspath(path))
        if doc_id is None:  # fișier necunoscut (ex. .registry.json) -> ignorăm
            return
        self.emit({
            "event_id": str(uuid.uuid4()), "document_id": doc_id, "agent_id": AGENT_ID,
            "event_type": event_type, "source": "inotify", "timestamp": now_iso(),
            "process_name": None, "username": None, "is_test": False, "test_id": None,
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
