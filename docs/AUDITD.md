# HoneyFusion: auditd (cine a deschis fișierul)

**Cine rulează:** M1 (Kali Linux, terminalul Kali). **Opțional**: fără auditd agentul merge ca până acum.

## De ce
`inotify` (watchdog) vede *ce* s-a întâmplat (deschis, modificat, șters, mutat), dar nu *cine*.
`auditd` (auditul din kernel) știe utilizatorul și procesul. Agentul citește `/var/log/audit/audit.log`
și completează în eveniment `username` și `process_name`. Contractul API nu se schimbă: câmpurile
existau deja, doar că erau `null`. Când informația vine din auditd, `source` devine `"inotify+auditd"`.

## Pași (o singură dată)
Terminal Kali, director `~/honeyshare`:

```bash
git pull                                   # ia codul nou (branch-ul feature/agent)
source .venv/bin/activate
python -m agent.main --local --no-auditd   # o dată, ca să existe data/honeyfiles/ ; oprește cu Ctrl+C
sudo bash agent/setup_auditd.sh            # instalează auditd + adaugă regula "honeyshare"
```
Scriptul pune în `/etc/audit/rules.d/honeyshare.rules` regula
`-w <folder honeyfiles> -p rwa -k honeyshare` (r = citire, w = scriere, a = schimbare atribute).
La final trebuie să vezi regula în `auditctl -l`.

## Pornire agent cu auditd
`/var/log/audit/audit.log` poate fi citit doar de root, deci agentul se pornește cu `sudo`:

```bash
cd ~/honeyshare
sudo .venv/bin/python -m agent.main            # sau cu --dry-run ca să vezi JSON-ul pe ecran
```
La pornire apare în log una din două linii:
- `auditd ACTIV: citesc /var/log/audit/audit.log` → funcționează;
- `auditd INACTIV: <motiv>. Continui doar cu inotify` → agentul merge ca înainte (fallback).

Dezactivare explicită: `--no-auditd` sau `AUDITD=off` în `.env`. Alt fișier de log (teste): `AUDIT_LOG=/cale`.

## Test (demo)
Terminal 1: agentul în `--dry-run` (vezi mai sus). Terminal 2 (alt terminal Kali, ca user normal):

```bash
cat ~/honeyshare/data/honeyfiles/Passwords_Backup.txt
```
Rezultat așteptat în terminalul 1 (JSON):
`"event_type": "FILE_OPENED", "source": "inotify+auditd", "process_name": "cat", "username": "kali"`.
Verificare independentă a auditd: `sudo ausearch -k honeyshare -i | tail -n 12`.

## Limite reale (de spus onest la prezentare)
- Nu detectăm „citirea” ca tip separat: inotify raportează `FILE_OPENED`. auditd doar adaugă *cine*.
- Atribuirea se face după **cale + fereastră de 2 secunde**. Dacă două procese ating același fișier în
  aceeași fereastră, se poate atribui celui mai apropiat în timp.
- `username` este utilizatorul sesiunii de login (`auid`), deci rămâne `kali` și când comanda rulează cu `sudo`.
  Pentru procese fără sesiune de login se folosește uid-ul procesului.
- Citirile proprii ale agentului (hash SHA-256, self-test) sunt ignorate după PID, nu generează alerte.
- Accesele eșuate (`permission denied`) sunt ignorate: fișierul nu a fost accesat.
- Agentul rulat cu `sudo` are drepturi mari: acceptabil pentru MVP/demo local, nu pentru producție.
- Dacă regulile auditd sunt blocate (`-e 2`), regula nouă se încarcă doar după restart.
