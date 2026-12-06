# HoneyShare — Scenariu demo (≈5 minute)

Pregătire: pornește backend-ul și agentul (vezi `README.md`), deschide <http://127.0.0.1:5000/>, creează 2–3 documente-capcană
(`POST /api/documents`) și așteaptă ~20 s. Bannerul „HoneyHealth” trebuie să arate agentul ONLINE și documentele cu integritate PASSED.
Fallback fără backend: <http://127.0.0.1:5000/?mock=1> (date fictive, marcat „Connected (MOCK)”).

1. **Verify** — apasă *Run Health Test*: după câteva secunde „Ultimul self-test” devine PASSED și protecția VERIFIED
   (necesită agent ONLINE, self-test reușit și toate documentele verificate).
2. **Detect** — pe mașina agentului: `cat data/honeyfiles/Employee_Salaries.csv`. În ~2 s apare un incident în timeline.
3. **Understand** — deschide incidentul: evenimente, „De ce acest scor”, utilizator/proces (dacă auditd e activ), istoric utilizator.
   *Bonus IP sursă:* de pe alt calculator `ssh kali@<ip-VM>` apoi `cat` pe un honeyfile: incidentul arată „IP sursă” (vezi `docs/AUDITD.md`).
4. **Respond** — citește recomandarea (doar recomandă), exportă raportul `.md`/`.pdf`, apasă *Resolve*.
5. **Integritate** — `echo x >> data/honeyfiles/Employee_Salaries.csv`: documentul devine FAILED, protecția DEGRADED.
6. **Coverage proof** — cardul „Coverage proof” arată ce a DEMONSTRAT HoneyHealth (heartbeat, deschidere/modificare/mutare/ștergere, integritate SHA-256) și procentul. După *Run Health Test* ajunge la 100% VERIFIED; la pasul 5 scade (integritate PICAT) și trece în DEGRADED; la pasul 7 scade și heartbeat-ul.
7. **Offline** — oprește agentul: după 20 s starea devine OFFLINE.

Testează doar pe sisteme autorizate, cu fișiere fictive.
