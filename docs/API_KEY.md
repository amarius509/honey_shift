# API key pentru agent (X-API-Key)

Scop: doar agentul care știe cheia poate trimite evenimente, heartbeat, rapoarte de sănătate
și poate citi testele pending. Oricine altcineva primește **401** și lasă un incident în dashboard.

## 1. Generează cheia (o singură dată, de oricine din echipă)
```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```
Rezultatul (ex. `Qm3...`) este secretul. Dă-l celorlalți pe un canal privat, **nu în Git/chat public**.

## 2. Pune cheia în `.env` (pe fiecare mașină, în rădăcina proiectului; `.env` e în `.gitignore`)
Copiază `.env.example` în `.env`, apoi completează:

| Cine | Sistem / terminal | Linii în `.env` |
|---|---|---|
| M2 Albert (server) | Windows, PowerShell, `honeyshare\` | `AGENT_API_KEY=<cheia>` |
| M1 Bogdan (agent) | Kali, bash, `~/honeyshare` | `AGENT_API_KEY=<cheia>`, `BACKEND_URL=http://10.151.40.141:5000` |

Cheia trebuie să fie identică pe ambele. Repornește serverul și agentul după orice schimbare de `.env`.

## 3. Pornire
- Server (M2, PowerShell, `honeyshare\backend`): `uvicorn main:app --host 0.0.0.0 --port 5000`
- Agent (M1, Kali, `~/honeyshare`, cu `.venv` activ): `python -m agent.main`

## 4. Test cu curl (în Kali sau oriunde ajunge la server; înlocuiește `<CHEIA>`)
```bash
HB='{"agent_id":"AGENT-001","hostname":"kali","monitor_running":true,"tracked_files":3,"timestamp":"2026-12-05T10:00:00Z"}'
URL=http://10.151.40.141:5000

# 1. fără cheie           -> 401 {"status":"error","message":"Missing or invalid API key"}
curl -i -X POST $URL/api/agents/heartbeat -H 'Content-Type: application/json' -d "$HB"
# 2. cheie greșită        -> 401 (la fel)
curl -i -X POST $URL/api/agents/heartbeat -H 'Content-Type: application/json' -H 'X-API-Key: gresita' -d "$HB"
# 3. cheie corectă        -> 200 {"status":"ok","agent_id":"AGENT-001"}
curl -i -X POST $URL/api/agents/heartbeat -H 'Content-Type: application/json' -H 'X-API-Key: <CHEIA>' -d "$HB"
# 4. endpoint public      -> 200 (nu cere cheie)
curl -i $URL/api/ping
# 5. dashboard: după pașii 1-2, GET /api/incidents arată un incident BACKEND-GUARD "Unauthorized API access ..."
curl -s $URL/api/incidents
```

## 5. Teste automate (M2, `honeyshare\backend`, cu `.venv` activ)
```bash
pip install fastapi uvicorn python-docx reportlab httpx pytest python-dotenv
python -m pytest tests -v        # așteptat: 25 passed
```
Testele folosesc o bază de date temporară (`HONEYSHARE_DB_PATH`), nu `data/honeyshare.db`.

## Comportament și limite
- Dacă `AGENT_API_KEY` lipsește de pe server: endpoint-urile agentului răspund **500** cu mesaj clar (fail closed).
- Dacă agentul primește 401, **păstrează evenimentele în coadă** (max. 1000) și loghează o singură dată eroarea.
- Pe HTTP simplu cheia circulă necriptat: pe o rețea nesigură poate fi interceptată. Pentru demo în rețeaua echipei e acceptabil; HTTPS e pasul 6.
- `/api/risk/analyze` și restul endpoint-urilor de dashboard NU sunt protejate încă (login dashboard = pasul 2).
