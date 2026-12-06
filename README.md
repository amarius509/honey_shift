# HoneyShare — Verified Cyber Deception

Documente-capcană (honeyfiles) într-un mediu autorizat: **Detect → Verify → Understand → Respond**.
Agent (Python, watchdog/inotify + auditd opțional) → backend FastAPI + SQLite → dashboard HTML/JS (servit de același backend).
Contractul API: [`docs/API_CONTRACT.md`](docs/API_CONTRACT.md). Scenariul de demo: [`docs/DEMO.md`](docs/DEMO.md).

## Pornire dintr-o singură comandă (Linux / Kali)

```bash
cd ~/honeyshare
./honeyshare.sh start      # pornește tot: venv, backend, documente-capcană, auditd (dacă se poate), agent, Firefox
./honeyshare.sh status     # starea curentă (backend, agent, protecție, Telegram)
./honeyshare.sh demo       # scenariul de demo: Health test + o citire controlată + incidentul rezultat
./honeyshare.sh stop       # oprește curat backend-ul și agentul
./honeyshare.sh reset      # șterge baza de date și documentele-capcană (cere confirmare)
./honeyshare.sh logs       # urmărește logurile (sau: logs backend / logs agent)
```

`start` este idempotent (îl poți rula din nou fără să dubleze procesele) și rulează totul în fundal: poți închide terminalul.
Ce face, pe scurt: creează `.venv` și instalează `requirements.txt` dacă lipsesc; avertizează dacă `.env` are un `HONEY_DIR`
greșit (scriptul oricum forțează `data/honeyfiles` din proiect); oprește agenții porniți manual în alte taburi; pornește
backend-ul și așteaptă `/api/health`; creează 4 documente-capcană de demo doar dacă baza e goală; configurează auditd
(cere parola sudo o dată; fără auditd agentul pornește cu `--no-auditd`); pornește agentul și așteaptă heartbeat-ul;
deschide Firefox la <http://127.0.0.1:5000/>. Loguri și PID-uri: `.run/` (nu intră în Git).

Opțiuni `start`: `--no-auditd`, `--no-browser`, `--no-docs`, `--honeyai` (pornește Ollama dacă e instalat și rulează un ciclu HoneyAI). Variabile: `HONEYSHARE_PORT=5001`, `HONEYSHARE_INSTALL_AUDITD=1`
(instalează auditd fără întrebare). Dacă portul 5000 e ocupat de un backend din alt folder (tab vechi), scriptul
se oprește și îți spune ce PID să oprești — nu pornește peste el.

### Pornire manuală (3 terminale — doar dacă vrei să vezi fiecare proces separat)

**Terminal 1 — backend + dashboard** (din `backend/`): `cd backend && uvicorn main:app --host 127.0.0.1 --port 5000`
**Terminal 2 — agent** (din rădăcina proiectului): `python -m agent.main --no-auditd` sau `sudo .venv/bin/python -m agent.main` (cu auditd)
**Terminal 3 — documente-capcană** (agentul le sincronizează în ~10 secunde):
```bash
curl -s -X POST localhost:5000/api/documents -H 'Content-Type: application/json' \
  -d '{"name":"Employee_Salaries","department":"HR","file_type":"csv"}'
```
Nu amesteca pornirea manuală cu `honeyshare.sh` pe aceleași procese; dacă ai făcut-o, `./honeyshare.sh stop` le oprește pe toate.

Teste: `pytest tests/` (din rădăcina proiectului).

## Demo în rețea (backend pe alt calculator decât agentul)
- Backend: `uvicorn main:app --host 0.0.0.0 --port 5000` (doar în rețeaua de demo, nu public) și
  `export HONEYSHARE_PUBLIC_URL=http://<IP-backend>:5000` înainte de pornire (URL-ul din beacon-ul docx/pdf).
- Agent: `BACKEND_URL=http://<IP-backend>:5000 python -m agent.main` (sau în `.env`).

## Resetare pentru un demo curat
`./honeyshare.sh reset` (oprește tot, șterge baza și conținutul `data/honeyfiles`, păstrând folderul ca regula auditd să rămână validă), apoi `./honeyshare.sh start`.
(După o modificare reală a unui fișier, integritatea lui rămâne FAILED și protecția DEGRADED — comportament corect.)

## Limite cunoscute
- inotify raportează deschidere/modificare/ștergere/mutare; **nu** distinge sigur „citire”. Fără auditd, `username`/`process_name` rămân `null`.
- Self-testul dovedește lanțul fișier → agent → server → bază de date → dashboard, nu că orice atac ar fi detectat.
- Regulile de risc sunt deterministe (fără LLM); sistemul doar **recomandă**, nu execută acțiuni.

## Alerte Telegram (opțional)

1. @BotFather → `/newbot` → copiezi token-ul. Îi scrii botului un mesaj, apoi deschizi `https://api.telegram.org/bot<TOKEN>/getUpdates` și notezi `chat.id`.
2. În `.env` (nu merge în Git; model în `.env.example`): `TELEGRAM_BOT_TOKEN=...` și `TELEGRAM_CHAT_ID=...`.
3. Repornești backend-ul. Butonul „Test alertă Telegram” din dashboard trimite un mesaj marcat TEST. Detalii: `docs/API_CONTRACT.md` secțiunea 19.

## HoneyAI: capcane adaptive după trenduri (AI local, opțional)

Un panou nou în dashboard generează capcane fictive pe baza trendurilor actuale (chei cloud, token-uri SSO, backup de parole, VPN...),
cu un model AI **local** (Ollama, `llama3.2:3b`) sau, dacă Ollama nu rulează, cu Faker. Totul merge offline pe Kali.

```bash
curl -fsSL https://ollama.com/install.sh | sh && ollama pull llama3.2:3b   # o singură dată, cu internet
./honeyshare.sh start --honeyai        # sau: ./honeyshare.sh honeyai run (un ciclu), ./honeyshare.sh honeyai status
```
Ghid complet (utilizatorul `honeyai`, cron duminică 03:00, ce s-a testat și ce nu): [`docs/HONEYAI.md`](docs/HONEYAI.md). Contract: secțiunea 20 din `docs/API_CONTRACT.md`.

