"""HoneyHealth (partea agentului): verifică periodic existența și hash-ul SHA-256."""
import logging
import os
import time

from agent import client, guard
from agent.generator import load_registry, sha256_file

log = logging.getLogger("honeyshare.integrity")
CHECK_SECONDS = 15


def check_all():
    for d in load_registry():
        path = d["path"]
        exists = os.path.exists(path)
        ok = False
        if exists:
            with guard.quiet(path):  # citirea noastră nu trebuie să devină alertă
                ok = sha256_file(path) == d["sha256"]
        sent = client.send_health_report(d["document_id"], exists, ok)
        log.info("health %s exists=%s integrity_ok=%s trimis=%s", d["document_id"], exists, ok, sent)


def loop():
    time.sleep(3)
    while True:
        try:
            check_all()
        except Exception:
            log.exception("verificarea integrității a eșuat")
        time.sleep(CHECK_SECONDS)
