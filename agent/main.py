"""HoneyShare agent - punct de intrare.
Pornire:  python -m agent.main            (trimite către BACKEND_URL)
          python -m agent.main --dry-run  (doar afișează JSON, fără server)
          python -m agent.main --local    (creează documente locale, fără sincronizare cu backend-ul)
          sudo .venv/bin/python -m agent.main   (cu drept de citire pe audit.log: username/process_name prin auditd)
          --no-auditd  dezactivează sursa auditd (merge doar cu inotify)
"""
import argparse
import json
import logging
import os
import threading
import time

from agent import auditd, client, integrity, monitor, selftest, sync
from agent.generator import REGISTRY, create_honeyfiles, load_registry

HEARTBEAT_SECONDS = 5


def heartbeat_loop():
    while True:
        ok = client.send_heartbeat(len(load_registry()))
        client.flush()  # reîncearcă și evenimentele rămase în coadă
        logging.getLogger("honeyshare.agent").info("heartbeat %s", "ok" if ok else "ESUAT")
        time.sleep(HEARTBEAT_SECONDS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="doar afișează evenimentele")
    parser.add_argument("--local", action="store_true", help="documente create local, fără sync cu backend")
    parser.add_argument("--no-auditd", action="store_true", help="nu folosi auditd (doar inotify)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    local = args.dry_run or args.local
    if local and not os.path.exists(REGISTRY):
        create_honeyfiles()
    if not local:
        sync.sync_documents()  # prima sincronizare, înainte de pornirea monitorului
    selftest.ensure_file()
    auditd.start(enabled=not args.no_auditd)  # opțional: completează username/process_name

    if args.dry_run:
        emit = lambda ev: print(json.dumps(ev), flush=True)
    else:
        emit = client.send_event
        threading.Thread(target=heartbeat_loop, daemon=True).start()
        if not args.local:
            threading.Thread(target=sync.loop, daemon=True).start()
        threading.Thread(target=integrity.loop, daemon=True).start()
        threading.Thread(target=selftest.loop, daemon=True).start()
    monitor.run(emit)


if __name__ == "__main__":
    main()
