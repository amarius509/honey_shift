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

## IP sursă (conexiuni SSH)
Dacă cel care atinge honeyfile-ul s-a conectat prin SSH, agentul trimite și `source_ip` (adresa clientului).
Cum: sshd scrie în audit.log la login înregistrări `USER_LOGIN` / `USER_START` cu `ses=<număr>` și `addr=<IP>`;
înregistrarea fișierului atins are același `ses`, deci agentul leagă sesiunea de IP. Dacă sesiunea a început
înainte de pornirea agentului, înregistrarea se caută în `audit.log` (și `audit.log.1`); ca ultimă variantă se citește `who`.
Local (tastatură/VM) nu există IP: `source_ip` rămâne `null`, iar dashboard-ul scrie „local”.

Test în Kali (agentul pornit cu `sudo`, vezi mai sus). De pe ALT calculator, în aceeași rețea cu VM-ul:
```bash
ssh kali@<ip-VM>                       # IP-ul VM-ului: `ip -4 addr` în Kali
cat ~/honeyshare/data/honeyfiles/Employee_Salaries_HS-001.csv    # numele exact: ls ~/honeyshare/data/honeyfiles/
```
Verificare independentă în Kali: `sudo ausearch -m USER_START -i | tail -n 5` trebuie să arate `addr=<IP-ul calculatorului>`.
Rezultat așteptat: `"source_ip": "<IP-ul calculatorului de pe care ai făcut ssh>"` în JSON-ul agentului
și „IP sursă” în dashboard, în incident, în istoricul utilizatorului și în raportul exportat.
(VM-ul VirtualBox trebuie să fie în mod *Bridged Adapter*, altfel calculatorul tău nu ajunge la el.)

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
- IP sursă: apare doar pentru sesiuni remote prezente în auditd (sshd). `su`/`sudo` păstrează sesiunea, deci IP-ul rămâne.
  Un tunel, un NAT sau un jump-host arată IP-ul ultimului hop, nu neapărat al atacatorului real.
  Dacă auditd nu rulează sau sesiunea nu e găsită, `source_ip` este `null` (nu se inventează).
