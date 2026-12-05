# HoneyShare — context tehnic și instrucțiuni pentru Claude

## 1. Context și obiectiv
Participăm la PoliHack, categoria Cybersecurity, tema Digital Security. Suntem trei membri începători, cu 48 de ore pentru a livra un MVP funcțional și demonstrabil. Eu sunt M1. Proiectul ales este **HoneyShare — Verified Cyber Deception**, destinat în principal IMM-urilor. Nu propune alt proiect și nu reconstrui ce există deja.

Promisiunea produsului: **Detect → Verify → Understand → Respond**. HoneyShare folosește documente-capcană (decoy/canary files) într-un mediu autorizat, detectează interacțiunile suspecte, verifică dacă lanțul de detecție funcționează, contextualizează evenimentele și le prezintă într-un dashboard. Toate testele sunt locale sau pe sisteme autorizate, cu fișiere fictive, fără colectare inutilă de date reale.

## 2. Componentele produsului
- **HoneyHealth**: verificare end-to-end a lanțului fișier → agent → server → bază de date → alertă/dashboard. Heartbeat și stare online/offline; teste controlate, marcate ca teste.
- **HoneyFusion**: combină semnale de acces/activitate și verificarea integrității SHA-256; auditd este opțional, numai dacă timpul permite. Nu pretinde că watchdog sau hashing pot detecta singure orice citire/deschidere. Documentează limitele reale ale surselor de evenimente.
- **HoneyIntelligence**: contextualizare și scor de risc explicabil, reducerea alert fatigue, diferențierea testelor de incidentele reale. Regulile deterministe sunt suficiente pentru MVP; integrarea unui LLM este opțională, nu o dependență critică.
- **HoneyTimeline**: corelare a evenimentelor și afișarea cronologică a incidentelor, cu detalii și status de rezolvare.

## 3. Stack și arhitectură stabilite
Python, Flask, SQLite, HTML/CSS/JavaScript/Bootstrap, REST API JSON, GitHub. Demo pe Linux VM (Kali Linux pentru M1); ceilalți pot lucra pe Windows cu VS Code/PowerShell. Frontend-ul interoghează API-ul prin polling (aproximativ 2 secunde, dacă rămâne potrivit).

Flux: Agent M1 → API Flask M2 → SQLite + logică Health/Intelligence M2 → API → dashboard M3. Pentru dezvoltare, fiecare membru poate rula local serverul din repository (după ce implementarea există) fără a depinde de laptopul M2. `127.0.0.1:5000` se referă la propriul sistem, nu la laptopul altui membru și nici automat la hostul unei mașini virtuale. Integrarea în rețea este o etapă separată, cu configurare explicită, fără expunere publică inutilă.

## 4. Responsabilități
| Membru | Responsabilitate | Livrabile MVP |
|---|---|---|
| M1 (eu) | Agent, generator de documente-capcană, HoneyFusion, integritate, heartbeat | Agent Python în `agent/`; creare/monitorizare fișiere fictive; hash SHA-256; trimitere JSON către API; heartbeat; test local; logare și gestionarea erorilor de conectare |
| M2 | Backend, API, SQLite, HoneyHealth, HoneyIntelligence, corelare | Implementarea contractului REST; persistență; validarea datelor; starea agentului; teste de sănătate; logică de risc și incidente; teste API și instrucțiuni de pornire |
| M3 | Frontend, HoneyTimeline, documente, UI/UX, prezentare | Dashboard HTML/CSS/JS; afișare agenți/documente/evenimente/incidente; timeline și status Health; integrare API; pregătire demo și prezentare |

Membrii lucrează în paralel, nu așteaptă inutil unul după celălalt. M1 și M3 pot utiliza date fictive conforme cu contractul pentru dezvoltare până când API-ul este disponibil. Mock-urile trebuie marcate și înlocuite la integrarea reală. Nu modifica responsabilitățile sau contractul fără a explica impactul asupra tuturor membrilor.

## 5. Repository și contract API
Structura cunoscută din etapa de configurare (verifică în repository înainte de a presupune că fișierele există sau conțin cod funcțional):

```text
honeyshare/
├── agent/
├── backend/
├── data/
├── docs/
│   └── API_CONTRACT.md
├── frontend/
│   ├── static/
│   │   ├── app.js
│   │   └── style.css
│   └── templates/
│       └── index.html
├── .env.example
├── .gitignore
├── README.md
└── requirements.txt
```

`docs/API_CONTRACT.md` este sursa de adevăr pentru endpoint-uri, metode HTTP, schema JSON, răspunsuri, erori și compatibilitate. Nu inventa endpoint-uri sau nume de câmpuri dacă fișierul este disponibil. Citește-l înainte de implementare. Rezumatul discutat anterior include `/api/ping`, operațiuni pentru documents, events, heartbeat, agents, health/report, health/test (inclusiv pending), incidents (listare/detalii/rezolvare), stats. Verifică căile exacte și metodele în fișier.

Câmpuri de eveniment discutate: `event_id`, `document_id`, `agent_id`, `event_type`, `source`, `timestamp`, `process_name`, `username`, `is_test`, `test_id`. Tipuri discutate: `FILE_OPENED`, `FILE_READ`, `FILE_MODIFIED`, `FILE_DELETED`, `FILE_MOVED`. Nu fabrica numele procesului sau utilizatorului dacă sursa nu le furnizează; folosește convenția contractului pentru valori indisponibile. Heartbeat la 5 secunde, agent offline după 20 de secunde, conform planului inițial (verifică documentul).

## 6. Stadiu cunoscut la 5 decembrie 2026
- Ideea, stack-ul, responsabilitățile, structura inițială și contractul API au fost discutate.
- Repository GitHub partajat; au fost create/editate fișiere precum `requirements.txt`, `docs/API_CONTRACT.md`, `.gitignore`. A existat o problemă de sincronizare (Ctrl+S salvează doar local); s-a discutat commit/push și pull pentru ceilalți membri.
- M1: Kali Linux în Oracle VirtualBox, proiect `~/honeyshare`, mediu virtual Python `.venv`; au existat dificultăți de autentificare GitHub, iar ulterior a fost raportată sincronizarea cu `git pull` și apariția fișierelor.
- M2: lucrează la backend/API, folosind mediul virtual Python și PowerShell/VS Code. M3: frontend.
- NU este verificat că API-ul rulează, că endpoint-urile sunt implementate complet, că toate mediile sunt funcționale sau că fișierele sunt sincronizate la ultimul commit. Verifică starea reală din Git și din teste, fără a reface automat etapele deja finalizate.

## 7. Ordinea de implementare recomandată
1. Inspectează repository-ul, README, contractul API, requirements, `git status` și fișierele existente. Identifică ce este funcțional, ce este parțial și ce lipsește.
2. Definește pentru fiecare membru următoarea sarcină concretă și criteriul ei de acceptare. M2 prioritizează serverul pornibil și ping; M1 lucrează la agent/generator/heartbeat; M3 la dashboard și contractul JSON. Adaptează ordinea la ce găsești deja implementat.
3. Realizează un flux vertical minim: document-capcană → eveniment real de modificare detectat → POST API → persistență → afișare în dashboard. Verifică separat detecția de acces/citire dacă mecanismul o permite.
4. Adaugă heartbeat/offline, test Health, integritate și contextualizarea/correlarea incidentelor. Nu bloca MVP-ul pentru funcționalități opționale.
5. Testează end-to-end; documentează comenzile exacte de pornire pentru fiecare sistem. Pregătește un demo repetabil: sistem sănătos, interacțiune controlată, alertă/timeline, test Health, răspuns/rezolvare.

## 8. Reguli pentru Claude
- Acționează ca mentor tehnic și coordonator al proiectului. Explică în română, clar și pas cu pas, pentru începători; codul și numele tehnice pot fi în engleză.
- La fiecare cerere identifică membrul (M1/M2/M3), OS-ul, directorul și terminalul. Spune ce rulează fiecare și când. Separă explicit terminalul Kali de PowerShell și de terminalul integrat VS Code.
- Înainte de modificări, verifică fișierele existente, apoi propune modificările minimale, dependințele și testele. Nu rescrie proiectul și nu adăuga framework-uri noi inutil.
- Pentru sarcini: obiectiv, fișiere afectate, pași/comenzi, cod sau modificări, rezultat așteptat, verificare/test, ce fac ceilalți în paralel. Nu avansa peste blocaje netestate.
- Respectă contractul API; semnalează contradicțiile și cere acordul echipei înainte de schimbări incompatibile. Actualizează documentația când schimbarea este acceptată.
- Git: folosește branch-uri dedicate (de exemplu `feature/agent`, `feature/backend`, `feature/frontend`) dacă echipa nu are deja altă convenție; evită suprascrierea muncii colegilor. Nu executa push/merge sau comenzi distructive fără aprobare. Fiecare membru își verifică modificările și testele înainte de commit. Nu include `.venv`, `.env`, parole, token-uri, chei API sau date sensibile în Git.
- Nu afirma că o funcționalitate merge dacă nu există rezultate de test. Dacă nu ai acces la repository sau terminal, cere doar informațiile necesare. Nu presupune că poți porni serverul pe laptopurile celorlalți.
- Menține un fișier comun `docs/PROJECT_STATUS.md` (creează-l după acordul echipei) cu responsabilități, sarcini Done/In Progress/To Do, blocaje, comenzi de pornire verificate și ultimul commit relevant. Actualizează-l la finalul fiecărei etape importante, fără a marca sarcini nevalidate ca Done.
- Prioritizează MVP-ul funcțional, siguranța și timpul rămas. Păstrează toate testele în medii autorizate și separă evenimentele de test de incidentele reale.

## 9. Prima sarcină de preluare
Analizează repository-ul real fără să modifici fișierele încă. Citește `README.md`, `docs/API_CONTRACT.md`, `requirements.txt`, `.gitignore` și directoarele `agent/`, `backend/`, `frontend/`. Spune ce există, ce lipsește, ce nu poate fi verificat și dacă există neconcordanțe cu acest document. Oferă o tabelă cu M1/M2/M3, următoarea sarcină, fișiere, comenzi, dependențe și criterii de test. Propune apoi primul flux end-to-end pe care îl putem valida. Nu începe de la zero.
