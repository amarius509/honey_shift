# HoneyShare — Scenariu demo (≈5 minute)

Pregătire (o singură comandă): `./honeyshare.sh reset` (doar pentru un demo curat) apoi `./honeyshare.sh start` — pornește backend-ul,
creează documentele-capcană de demo, configurează auditd și pornește agentul; deschide <http://127.0.0.1:5000/>.
Verifică cu `./honeyshare.sh status`. Scurtătură: `./honeyshare.sh demo` rulează singur pașii 1–2 (Health test și o citire controlată) în terminal. Bannerul „HoneyHealth” trebuie să arate agentul ONLINE și documentele cu integritate PASSED.
Fallback fără backend: <http://127.0.0.1:5000/?mock=1> (date fictive, marcat „Connected (MOCK)”).

1. **Verify** — apasă *Run Health Test*: după câteva secunde „Ultimul self-test” devine PASSED și protecția VERIFIED
   (necesită agent ONLINE, self-test reușit și toate documentele verificate).
2. **Detect** — pe mașina agentului: `cat data/honeyfiles/Employee_Salaries.csv` (sau `./honeyshare.sh demo`). În ~2 s apare un incident în timeline.
3. **Understand** — deschide incidentul: evenimente, „De ce acest scor”, utilizator/proces (dacă auditd e activ), istoric utilizator.
   *Bonus IP sursă:* de pe alt calculator `ssh kali@<ip-VM>` apoi `cat` pe un honeyfile: incidentul arată „IP sursă” (vezi `docs/AUDITD.md`).
4. **Respond** — citește recomandarea (doar recomandă), exportă raportul `.md`/`.pdf`, apasă *Resolve*.
5. **Integritate** — `echo x >> data/honeyfiles/Employee_Salaries.csv`: documentul devine FAILED, protecția DEGRADED.
6. **Coverage proof** — cardul „Coverage proof” arată ce a DEMONSTRAT HoneyHealth (heartbeat, deschidere/modificare/mutare/ștergere, integritate SHA-256) și procentul. După *Run Health Test* ajunge la 100% VERIFIED; la pasul 5 scade (integritate PICAT) și trece în DEGRADED; la pasul 7 scade și heartbeat-ul.
7. **Offline** — oprește agentul (`./honeyshare.sh stop` oprește tot; ca să oprești doar agentul: `kill $(cat .run/agent.pid)`, cu `sudo` dacă rulează cu auditd): după 20 s starea devine OFFLINE.

Testează doar pe sisteme autorizate, cu fișiere fictive.
