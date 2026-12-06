# HoneyShare — Verified Cyber Deception

Documente-capcană (honeyfiles) într-un mediu autorizat: **Detect → Verify → Understand → Respond**.
Agent (Python, watchdog/inotify + auditd opțional) → backend FastAPI + SQLite → dashboard HTML/JS (servit de același backend).
Contractul API: [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md). Scenariul de demo: [`docs/DEMO.md`](docs/DEMO.md).

## Pornire rapidă (Linux / Kali, un singur calculator)

```bash
cd ~/honeyshare
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

**Terminal 1 — backend + dashboard** (din folderul `backend/`):
```bash
cd backend && uvicorn main:app --host 127.0.0.1 --port 5000
```
Dashboard: <http://127.0.0.1:5000/> (fără `?mock=1` folosește backend-ul real).

**Terminal 2 — agent** (din rădăcina proiectului):
```bash
python -m agent.main --no-auditd          # doar inotify
sudo .venv/bin/python -m agent.main       # cu auditd: username + process_name (HoneyFusion)
```

**Terminal 3 — creează documentele-capcană** (agentul le sincronizează în ~10 secunde):
```bash
curl -s -X POST localhost:5000/api/documents -H 'Content-Type: application/json' \
  -d '{"name":"Employee_Salaries","department":"HR","file_type":"csv"}'
```

Teste: `pytest tests/` (din rădăcina proiectului).

## Demo în rețea (backend pe alt calculator decât agentul)
- Backend: `uvicorn main:app --host 0.0.0.0 --port 5000` (doar în rețeaua de demo, nu public) și
  `export HONEYSHARE_PUBLIC_URL=http://<IP-backend>:5000` înainte de pornire (URL-ul din beacon-ul docx/pdf).
- Agent: `BACKEND_URL=http://<IP-backend>:5000 python -m agent.main` (sau în `.env`).

## Resetare pentru un demo curat
Oprește backend-ul și agentul, apoi: `rm -rf data/honeyshare.db data/honeyfiles` și repornește.
(După o modificare reală a unui fișier, integritatea lui rămâne FAILED și protecția DEGRADED — comportament corect.)

## Limite cunoscute
- inotify raportează deschidere/modificare/ștergere/mutare; **nu** distinge sigur „citire”. Fără auditd, `username`/`process_name` rămân `null`.
- Self-testul dovedește lanțul fișier → agent → server → bază de date → dashboard, nu că orice atac ar fi detectat.
- Regulile de risc sunt deterministe (fără LLM); sistemul doar **recomandă**, nu execută acțiuni.

## Alerte Telegram (opțional)

1. @BotFather → `/newbot` → copiezi token-ul. Îi scrii botului un mesaj, apoi deschizi `https://api.telegram.org/bot<TOKEN>/getUpdates` și notezi `chat.id`.
2. În `.env` (nu merge în Git; model în `.env.example`): `TELEGRAM_BOT_TOKEN=...` și `TELEGRAM_CHAT_ID=...`.
3. Repornești backend-ul. Butonul „Test alertă Telegram” din dashboard trimite un mesaj marcat TEST. Detalii: `docs/API_CONTRACT.md` secțiunea 19.
