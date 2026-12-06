"""CLI HoneyAI.  Rulare:  python -m honeyai.run [--trigger cron|cli] [--dry-run] [--status]

  (fără opțiuni)  un ciclu complet: trenduri -> generare -> înregistrare -> verificare -> jurnal
  --dry-run       arată ce ar face (generator, plan de rotație), fără să creeze/retragă nimic
  --status        arată dacă Ollama și backend-ul sunt accesibile

Cron (duminică 03:00), ca utilizatorul `honeyai`: vezi deploy/honeyai/setup_honeyai.sh
"""
import argparse
import json
import logging
import sys

from honeyai import config, llm, rotation
from honeyai import trends as trends_mod
from honeyai.client import ApiError, HttpApi
from honeyai.runner import run_rotation


def main(argv=None):
    p = argparse.ArgumentParser(prog="honeyai.run")
    p.add_argument("--trigger", default="cli", choices=["cli", "cron", "manual"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--status", action="store_true")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    config.load_dotenv_if_present()
    settings = config.load_settings()
    api = HttpApi(settings.backend_url, settings.api_key)
    client, detail = llm.pick_client(settings)
    data = trends_mod.load(settings.trends_file)

    if args.status:
        print(f"backend : {settings.backend_url}")
        try:
            api.get("/api/ping")
            print("          răspunde")
        except ApiError as e:
            print(f"          NU răspunde ({e.message})")
        print(f"AI      : {client.label if client else 'faker'}  ({detail})")
        print(f"trenduri: {len(data['trends'])} din {data['source']} (revizuit {data.get('reviewed', '?')})")
        print(f"profil  : {settings.profile.company}, {settings.profile.domain}, {', '.join(settings.profile.departments)}")
        return 0

    if args.dry_run:
        docs = [d for d in api.get("/api/documents") if d.get("origin") == "honeyai"]
        plan = rotation.plan_rotation(docs, api.get("/api/honeyai/touch-stats"), data["trends"],
                                      max_traps=settings.max_traps, fraction=settings.replace_fraction)
        print(json.dumps({"generator": client.label if client else "faker", "plan": plan}, indent=2, ensure_ascii=False))
        return 0

    try:
        record = run_rotation(api, settings, trigger=args.trigger, client=client)
    except ApiError as e:
        print(f"EROARE: {e}", file=sys.stderr)
        return 1
    created = [i for i in record["items"] if i["action"] == "created"]
    retired = [i for i in record["items"] if i["action"] == "retired"]
    print(f"run {record['run_id'][:8]} status={record['status']} generator={record['generator']} "
          f"create={len(created)} retrase={len(retired)}")
    for i in record["items"]:
        print(f"  {i['action']:8} {i.get('document_id', '-'):8} {i.get('filename', ''):45} "
              f"{i.get('trend_id', '')}  {i.get('verification') or ''}")
    return 0 if record["status"] != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
