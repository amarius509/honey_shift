# HoneyAI — capcane adaptive după trenduri (AI local, pentru demo pe Kali)

HoneyAI creează automat documente-capcană **100% fictive**, în stilul firmei, pe tipurile de date pe care atacatorii le caută acum
(chei cloud, token-uri SSO, backup de parole, acces VPN, state de plată, inventar de servere, date clienți/pacienți). Le înregistrează
ca orice altă capcană (`POST /api/documents`), HoneyHealth le verifică imediat, iar tot ce s-a întâmplat apare într-un **jurnal de audit** în dashboard.

Totul rulează **local**, fără internet: AI-ul este un model mic prin **Ollama**. Dacă Ollama nu rulează, sistemul trece singur pe **Faker**
(șabloane + date false generate de cod), deci demo-ul nu cade niciodată. Claude API există doar ca opțiune (`ANTHROPIC_API_KEY`), nu e necesar.

## Cum funcționează (pe scurt)

```
trends.json (local, cu sursele) ─▶ alegere trend (greutate × atingeri istorice)
        ─▶ AI local (Ollama) scrie un ȘABLON cu locuri goale  ─┐ (dacă AI-ul lipsește/greșește: șablonul din trends.json)
        ─▶ codul pune valori fictive (Faker + generatoare proprii)
        ─▶ VALIDATOR: fără date reale, fără cod executabil
        ─▶ POST /api/documents (backend scrie fișierul, calculează SHA-256, setează data de modificare)
        ─▶ agentul sincronizează și raportează ─▶ HoneyHealth: „verificat” ─▶ jurnal de audit (dashboard + raport)
```

**De ce e sigur să folosim un AI mic:** modelul nu scrie niciodată valori. Scrie doar structura (`{NAME},{EMAIL},{IBAN}`), iar valorile le pune codul.
Orice șablon cu e-mail, IBAN, IP, token sau număr lung scris „literal” este respins; la fel orice cod (`#!/bin/sh`, `<script>`, `curl | sh`, `$(...)`, formule CSV `=...`).
Fișierul final mai trece o dată prin validare (IBAN cu cifră de control greșită, carduri care nu trec Luhn, e-mailuri doar pe domeniul firmei, JSON valid, maximum 20 KB).
Backend-ul validează din nou orice conținut primit (apărare în adâncime).

## Pași pe Kali (M1) — terminalul Kali, folderul `~/honeyshare`

Cerințe: Kali în VirtualBox cu **cel puțin 4 GB RAM** (recomand 6 GB) și ~3 GB liberi pe disc pentru model.

1. Actualizează codul (după ce PR-ul e aprobat și merge-uit; până atunci: `git fetch && git checkout <branch-ul PR-ului>`):
   ```bash
   cd ~/honeyshare && git pull
   ```
2. **O singură dată, cu internet:** instalează Ollama și descarcă modelul recomandat.
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ollama pull llama3.2:3b
   ```
   De ce `llama3.2:3b`: ocupă ~2 GB și rulează pe CPU fără placă video. Dacă VM-ul e prea lent, pune în `.env`: `HONEYAI_OLLAMA_MODEL=qwen2.5:3b` (după `ollama pull qwen2.5:3b`) sau `HONEYAI_LLM=faker` ca să nu folosești AI.
3. Profilul firmei în `.env` (copiază liniile din `.env.example`; fișierul **nu** merge în Git). Doar domeniul și departamentele:
   ```
   HONEYAI_COMPANY_NAME=Clinica Exemplu
   HONEYAI_COMPANY_DOMAIN=clinica-exemplu.ro
   HONEYAI_DEPARTMENTS=HR,Financiar,IT
   ```
   Pentru demo poți lăsa implicitul `clinica-demo.example` (domeniu rezervat, nu poate exista real).
4. Pornește tot și rulează primul ciclu:
   ```bash
   ./honeyshare.sh start --honeyai
   ```
   (Primul ciclu poate dura câteva minute pe CPU: modelul scrie un șablon per capcană, apoi se așteaptă confirmarea HoneyHealth, ~15–25 s.)
5. Deschide dashboard-ul (<http://127.0.0.1:5000/>) → panoul **HoneyAI**: trenduri cu sursele lor, capcanele active cu eticheta trendului,
   butonul **Regenerează acum**, jurnalul de audit (click pe o rulare = detalii pe fiecare fișier și verificarea HoneyHealth).
6. Comenzi utile:
   ```bash
   ./honeyshare.sh honeyai status    # Ollama și backend: ce generator se folosește
   ./honeyshare.sh honeyai run       # încă un ciclu (rotește ~30%)
   ./honeyshare.sh honeyai ollama    # pornește `ollama serve` dacă nu rulează
   ```

## Rotire și învățare

- La fiecare rulare (cron duminică 03:00, sau butonul) se înlocuiește ~30% din capcanele HoneyAI active (minim una).
- Se retrag **doar** capcanele care nu au fost atinse niciodată (cele mai vechi întâi). O capcană atinsă rămâne: a dovedit că atrage.
- Capcanele noi se aleg după greutatea trendului × (1 + atingerile istorice ale tipului); tipurile cu capcane niciodată atinse primesc greutate redusă la jumătate.
  Așa cresc capcanele de tipul celor atinse cel mai des. Regulile sunt deterministe și explicate în jurnal (câmpul `detail`).
- Retragerea nu creează alerte false: capcana dispare întâi din liste/registrul agentului, iar fișierul se șterge după 30 s.
- „Atingere” = eveniment real (`is_test = false`) pe acel document. Testele Health nu contează.

## Permisiuni restrânse: utilizatorul `honeyai` (opțional, recomandat pentru cron)

```bash
sudo ./deploy/honeyai/setup_honeyai.sh --dry-run      # vezi ce ar face, fără să modifice nimic
sudo ./deploy/honeyai/setup_honeyai.sh --firewall     # instalează (vezi mai jos ce înseamnă --firewall)
./honeyshare.sh restart                               # backend-ul citește noua cheie din .env
```
Ce obții:

| Cerință | Cum e respectată |
|---|---|
| Utilizator separat, fără sudo | `honeyai`: cont de sistem, fără shell de login, fără home, scriptul refuză dacă e în grupurile `sudo`/`wheel`/`adm` |
| Scrie doar în folderul de capcane | **Mai strict:** `honeyai` nu scrie nicăieri în folderul de capcane. Fișierele le scrie backend-ul, la cererea `POST /api/documents`. `honeyai` scrie doar în `/var/log/honeyai` (jurnalul lui text). Codul rulat e în `/opt/honeyai` (proprietar root, doar citire) |
| Rețea doar spre trenduri și API-ul AI | Trendurile sunt locale (fără rețea). Cu `--firewall`, regulile iptables permit pentru `honeyai` doar `127.0.0.1:5000` (backend) și `127.0.0.1:11434` (Ollama); cu `--allow-anthropic` și HTTPS 443 pentru Claude API. Regulile nu rezistă la repornire |
| Cheie API proprie, limitată | `HONEYAI_API_KEY` (antet `X-HoneyAI-Key`), în `/etc/honeyai/honeyai.env` (0640 `root:honeyai`). Cu cheia se pot doar: crea documente, citi statistici de atingere/trenduri/jurnal, scrie jurnalul, retrage capcane HoneyAI. Alerte, incidente, evenimente, health, rezolvare, ștergere: `403` |
| Cron duminică 03:00 | `/etc/cron.d/honeyai`. Pe Kali: `sudo apt install cron && sudo systemctl enable --now cron` |

Dezinstalare: `sudo ./deploy/honeyai/setup_honeyai.sh --uninstall`.

## Limite spuse deschis

- **Backend-ul MVP nu are autentificare generală.** Cheia HoneyAI limitează ce poate face *clientul HoneyAI*, nu ce poate face un alt client din rețea. Pentru izolare reală: backend doar pe `127.0.0.1` (așa pornește `honeyshare.sh`) și, ca pas următor, cheie obligatorie pe tot API-ul (există un patch în `reports/api_key_backend.patch`).
- **Trendurile sunt curatoriate manual** în `honeyai/trends.json` (selecție editorială pe baza ENISA Threat Landscape, Verizon DBIR, CISA KEV; fără cifre citate). Verificați la sursă înainte să citați ceva în prezentare. Citirea automată săptămânală din CISA KEV/RSS **nu e implementată** (pas următor); demo-ul merge offline din fișier.
- **Structura de foldere:** capcanele sunt într-un singur folder (agentul monitorizează non-recursiv). Realismul vine din nume în stilul firmei (același stil pentru aceeași firmă), ani consecvenți cu data de modificare și date de modificare variate (14–420 de zile în urmă). Subfoldere = pas următor (cere monitorizare recursivă în agent).
- **Datele sunt sintetice, nu „garantat inexistente”:** IBAN-urile au cifră de control invalidă, IP-urile sunt private, e-mailurile sunt pe domeniul firmei cu nume inventate, dar un nume sau un număr de telefon aleator ar putea coincide întâmplător cu unul real. Cheile/token-urile sunt șiruri aleatoare locale, nu provin de la nicio platformă.
- Validatorul reduce riscul, nu îl elimină (reguli pe bază de șabloane). Fișierele rămân doar `csv`, `txt`, `json`.
- Doar un singur ciclu rulează o dată prin buton; cron + buton în același timp nu sunt coordonate între procese (rar, dar posibil: ar crea mai multe capcane decât limita până la următoarea rotire).

## Ce a fost testat și ce NU

Testat (în mediul de dezvoltare, Linux, fără VirtualBox): 80 de teste noi (`pytest tests/`, Ollama **simulat**) pentru validator, valori fictive, generator, rotire/învățare, cheia limitată, retragere, verificare, jurnal, butonul; plus un test cap-la-cap cu backend real, agent real (inotify) și un server HTTP care imită Ollama: 8 capcane create, toate „verificate” de HoneyHealth, o atingere reală a păstrat capcana și a crescut trendul ei, retragerea nu a produs alerte false; panoul din dashboard verificat în browser; instalarea reală a lui `setup_honeyai.sh` și rularea ca `honeyai` (nu poate scrie în folderul de capcane, nu poate citi `.env`, nu are sudo).

**Netestat pe Kali — de verificat la demo:**
1. Calitatea și viteza **modelului real** `llama3.2:3b` pe VM-ul vostru (aici am folosit un server fals). Dacă răspunsurile sunt respinse de validator, jurnalul arată „folosit șablonul fallback + Faker”: nu e o eroare.
2. Pornirea `ollama serve` din `honeyshare.sh` (dacă Ollama e deja serviciu systemd, scriptul îl folosește pe acela).
3. Declanșarea reală a cron-ului duminică 03:00 (verifică după: `tail /var/log/honeyai/honeyai.log`; sau rulează manual comanda din `/etc/cron.d/honeyai`).
4. Regulile `--firewall` (iptables, modulul `owner`) și Claude API (`ANTHROPIC_API_KEY`), testat doar cu simulare.
5. Interacțiunea cu auditd (am testat doar inotify).

Test rapid pe Kali, cu rezultat așteptat:
```bash
./honeyshare.sh honeyai status     # „Ollama: răspunde”, „generator efectiv = ollama:llama3.2:3b”
./honeyshare.sh honeyai run        # „status=ok”, 8 linii „created ... passed” (sau „pending” dacă agentul e lent)
ls ~/honeyshare/data/honeyfiles    # fișiere cu nume în stilul firmei
```
Apoi modifică una dintre capcane (`echo test >> data/honeyfiles/<fișier>`): apare un incident; la următorul ciclu acea capcană rămâne, iar tipul ei crește.

## Probleme frecvente

| Simptom | Cauză probabilă | Ce faci |
|---|---|---|
| Insigna din panou: „Fără AI: Faker” | Ollama nu rulează sau modelul nu e descărcat | `./honeyshare.sh honeyai ollama`; `ollama pull llama3.2:3b` |
| Jurnal: „respins/indisponibil ... fallback” | Modelul a scris ceva nevalid sau a depășit timpul (`HONEYAI_OLLAMA_TIMEOUT`, implicit 180 s) | Normal; capcana s-a creat cu Faker. Încearcă `qwen2.5:3b` sau mărește timpul |
| Verificare „în așteptare” | Agentul nu a raportat încă (la ~15–25 s) sau e oprit | `./honeyshare.sh status`; apasă din nou „Regenerează acum” mai târziu |
| `401` la POST /api/honeyai/runs | Cheia din `.env` (backend) diferă de cea din `/etc/honeyai/honeyai.env` | Aceeași valoare în ambele; `./honeyshare.sh restart` |
| `422` „Conținut respins de validator” la backend | Domeniul din profilul backend-ului diferă de cel al ciclului | Același `.env` pentru backend și pentru `honeyai` |
