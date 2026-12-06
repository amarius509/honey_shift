"""HoneyHealth self-test: agentul execută acțiuni reale pe fișiere dedicate, iar monitorul REAL le detectează.

Un test dovedește patru tipuri de detecție (HoneyHealth "Coverage proof", vezi docs/API_CONTRACT.md secțiunea 17):
  FILE_OPENED   - citește _selftest.txt
  FILE_MODIFIED - rescrie _selftest.txt
  FILE_MOVED    - redenumește _selftest.txt în _selftest_moved.txt și înapoi
  FILE_DELETED  - șterge _selftest_delete.txt (creat chiar înainte de test)
Toate evenimentele pleacă cu is_test=true și test_id, deci nu creează incidente. Fișierele sunt fictive.
"""
import logging
import os
import time

from agent import client
from agent.generator import HONEY_DIR

log = logging.getLogger("honeyshare.selftest")
TEST_FILE = os.path.join(HONEY_DIR, "_selftest.txt")
MOVED_FILE = os.path.join(HONEY_DIR, "_selftest_moved.txt")
DELETE_FILE = os.path.join(HONEY_DIR, "_selftest_delete.txt")
TEST_CONTENT = "fisier dedicat testului HoneyHealth (fictiv)\n"
STEP_SECONDS = 0.6  # lăsăm monitorul să emită evenimentul fiecărui pas
TEST_DOC_ID = "HS-TEST"
_active = None  # test_id-ul testului în desfășurare
_done = set()


def current():
    return _active


def is_test_path(path):
    """Fișierele pe care monitorul le tratează ca self-test (emit doar cât timp un test rulează)."""
    return os.path.abspath(path) in {os.path.abspath(TEST_FILE), os.path.abspath(DELETE_FILE)}


def ensure_file():
    os.makedirs(HONEY_DIR, exist_ok=True)
    if not os.path.exists(TEST_FILE):
        if os.path.exists(MOVED_FILE):  # un test întrerupt între cele două redenumiri
            os.replace(MOVED_FILE, TEST_FILE)
        else:
            with open(TEST_FILE, "w", encoding="utf-8") as f:
                f.write(TEST_CONTENT)


def run_test(test_id):
    global _active
    ensure_file()
    # pregătire în afara testului (_active e None => monitorul ignoră evenimentele de creare)
    with open(DELETE_FILE, "w", encoding="utf-8") as f:
        f.write(TEST_CONTENT)
    time.sleep(1.0)
    _active = test_id
    try:
        with open(TEST_FILE, encoding="utf-8") as f:  # FILE_OPENED (primul, ca testul să fie confirmat repede)
            f.read()
        time.sleep(STEP_SECONDS)
        with open(TEST_FILE, "w", encoding="utf-8") as f:  # FILE_MODIFIED
            f.write(TEST_CONTENT)
        time.sleep(STEP_SECONDS)
        os.rename(TEST_FILE, MOVED_FILE)  # FILE_MOVED
        time.sleep(STEP_SECONDS)
        os.rename(MOVED_FILE, TEST_FILE)  # revenire (calea _selftest_moved.txt nu emite evenimente)
        os.remove(DELETE_FILE)  # FILE_DELETED
        time.sleep(1.0)
    finally:
        _active = None
        ensure_file()
    _done.add(test_id)
    log.info("self-test %s executat (open, modify, move, delete)", test_id)


def loop():
    ensure_file()
    while True:
        try:
            for t in client.get_pending_tests():
                if t["test_id"] not in _done:
                    run_test(t["test_id"])
        except Exception:
            log.exception("self-test eșuat")
        time.sleep(5)
