"""HoneyShare agent - punct de intrare.
Pornire:  python -m agent.main            (trimite către BACKEND_URL)
          python -m agent.main --dry-run  (doar afișează JSON, fără server)
"""
import argparse
import json
import logging
import os
import threading
import time

from agent import client, integrity, monitor, selftest
from agent.generator import REGISTRY, create_honeyfiles, load_registry

HEARTBEAT_SECONDS = 5


def heartbeat_loop(tracked):
    while True:
        ok = client.send_heartbeat(tracked)
        client.flush()  # reîncearcă și evenimentele rămase în coadă
        logging.getLogger("honeyshare.agent").info("heartbeat %s", "ok" if ok else "ESUAT")
        time.sleep(HEARTBEAT_SECONDS)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="doar afișează evenimentele")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if not os.path.exists(REGISTRY):
        create_honeyfiles()
    tracked = len(load_registry())
    selftest.ensure_file()

    if args.dry_run:
        emit = lambda ev: print(json.dumps(ev), flush=True)
    else:
        emit = client.send_event
        threading.Thread(target=heartbeat_loop, args=(tracked,), daemon=True).start()
        threading.Thread(target=integrity.loop, daemon=True).start()
        threading.Thread(target=selftest.loop, daemon=True).start()
    monitor.run(emit)


if __name__ == "__main__":
    main()
