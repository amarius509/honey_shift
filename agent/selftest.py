"""HoneyHealth self-test: agentul citește un fișier dedicat, iar monitorul REAL detectează citirea."""
import logging
import os
import time

from agent import client
from agent.generator import HONEY_DIR

log = logging.getLogger("honeyshare.selftest")
TEST_FILE = os.path.join(HONEY_DIR, "_selftest.txt")
TEST_DOC_ID = "HS-TEST"
_active = None  # test_id-ul testului în desfășurare
_done = set()


def current():
    return _active


def ensure_file():
    os.makedirs(HONEY_DIR, exist_ok=True)
    if not os.path.exists(TEST_FILE):
        with open(TEST_FILE, "w", encoding="utf-8") as f:
            f.write("fisier dedicat testului HoneyHealth (fictiv)\n")


def run_test(test_id):
    global _active
    _active = test_id
    with open(TEST_FILE, encoding="utf-8") as f:  # deschiderea asta e detectată de monitor
        f.read()
    time.sleep(1.0)  # lăsăm monitorul să emită evenimentul cu is_test=true
    _active = None
    _done.add(test_id)
    log.info("self-test %s executat", test_id)


def loop():
    ensure_file()
    while True:
        try:
            for t in client.get_pending_tests():
                if t["test_id"] not in _done:
                    run_test(t["test_id"])
        except Exception:
            log.exception("self-test eșuat")
        time.sleep(2)
