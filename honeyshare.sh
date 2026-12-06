#!/usr/bin/env bash
# HoneyShare - pornire dintr-o singura comanda (Linux / Kali).
#
#   ./honeyshare.sh start [--no-auditd] [--no-browser] [--no-docs] [--honeyai]
#   ./honeyshare.sh stop
#   ./honeyshare.sh status
#   ./honeyshare.sh reset [--yes]        sterge baza de date si documentele-capcana (cu confirmare)
#   ./honeyshare.sh demo                 ruleaza scenariul de demo (Health test + o citire controlata)
#   ./honeyshare.sh open                 deschide dashboardul in browser
#   ./honeyshare.sh logs [backend|agent] urmareste logurile (Ctrl+C iese)
#   ./honeyshare.sh honeyai [status|ollama|run]   HoneyAI: stare AI local / porneste Ollama / un ciclu de generare
#
# Ce face "start" (idempotent: il poti rula de oricate ori):
#   1. verifica/creeaza .venv si instaleaza requirements.txt
#   2. verifica .env (avertizeaza la HONEY_DIR gresit) si procese ramase din alte taburi
#   3. porneste backend-ul (FastAPI + dashboard) in fundal, log in .run/backend.log
#   4. asteapta /api/health, creeaza documentele-capcana de demo daca nu exista
#   5. configureaza auditd daca se poate (altfel agentul merge doar cu inotify)
#   6. porneste agentul in fundal, log in .run/agent.log
#   7. deschide Firefox la http://127.0.0.1:5000/ si afiseaza un rezumat
#
# Toate procesele ruleaza in fundal, deci poti inchide terminalul. Doar mediu autorizat, fisiere fictive.

set -uo pipefail

HONEY_DIR_ENV_SHELL="${HONEY_DIR:-}"   # valoarea din shell, citita INAINTE sa fixam HONEY_DIR mai jos

SELF="$(readlink -f "${BASH_SOURCE[0]}")"
ROOT="$(dirname "$SELF")"
RUN_DIR="$ROOT/.run"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
HONEY_DIR="$ROOT/data/honeyfiles"
DB_FILE="$ROOT/data/honeyshare.db"
ENV_FILE="$ROOT/.env"
HOST="127.0.0.1"
PORT="${HONEYSHARE_PORT:-5000}"
API="http://$HOST:$PORT"
URL="$API/"

BACKEND_PID="$RUN_DIR/backend.pid"
AGENT_PID="$RUN_DIR/agent.pid"
BACKEND_LOG="$RUN_DIR/backend.log"
AGENT_LOG="$RUN_DIR/agent.log"
AUDITD_LOG="$RUN_DIR/auditd_setup.log"
OLLAMA_PID="$RUN_DIR/ollama.pid"
OLLAMA_LOG="$RUN_DIR/ollama.log"
INODE_FILE="$RUN_DIR/honeydir.inode"

# documente-capcana de demo: nume|departament|tip (se creeaza doar daca baza e goala)
DEMO_DOCS=("Employee_Salaries|HR|csv" "Passwords_Backup|IT|csv" "Clients_Contacts|Sales|csv" "Financial_Report|Finance|docx")

# ---------- afisare ----------
if [ -t 1 ]; then
  C_R=$'\033[31m'; C_G=$'\033[32m'; C_Y=$'\033[33m'; C_B=$'\033[34m'; C_D=$'\033[2m'; C_X=$'\033[0m'; C_BOLD=$'\033[1m'
else
  C_R=""; C_G=""; C_Y=""; C_B=""; C_D=""; C_X=""; C_BOLD=""
fi
info() { printf '%s\n' "${C_B}>>${C_X} $*"; }
ok()   { printf '%s\n' "${C_G}OK${C_X}  $*"; }
warn() { printf '%s\n' "${C_Y}ATENȚIE${C_X} $*" >&2; }
err()  { printf '%s\n' "${C_R}EROARE${C_X} $*" >&2; }
die()  { err "$*"; exit 1; }

# ---------- utilitare ----------
export NO_PROXY="127.0.0.1,localhost${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"

pyj() {  # ruleaza python izolat (-I); foloseste venv-ul daca exista
  local p="$PY"; [ -x "$p" ] || p="python3"
  "$p" -I -c "$@"
}
api_get()  { curl -fsS --noproxy '*' --max-time 4 "$API$1" 2>/dev/null; }
api_post() { curl -fsS --noproxy '*' --max-time 15 -X POST -H 'Content-Type: application/json' -d "$2" "$API$1" 2>/dev/null; }
jfield()   { pyj 'import sys,json; d=json.load(sys.stdin); print(d.get(sys.argv[1],""))' "$1" 2>/dev/null; }
jlen()     { pyj 'import sys,json; print(len(json.load(sys.stdin)))' 2>/dev/null; }

pid_alive() { [ -n "${1:-}" ] && [ -d "/proc/$1" ]; }
proc_cmd()  { tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null; }
read_pid()  { [ -f "$1" ] && tr -dc '0-9' < "$1" || true; }
# pid din fisier, doar daca procesul exista SI linia de comanda contine $2 (evita reutilizarea PID-urilor)
live_pid() {
  local pid; pid="$(read_pid "$1")"
  if pid_alive "$pid" && proc_cmd "$pid" | grep -q -- "$2"; then echo "$pid"; fi
}
is_tty() { [ -t 0 ] && [ -t 1 ]; }

SUDO=()
HAVE_SUDO=0
ensure_sudo() {
  if [ "$(id -u)" -eq 0 ]; then SUDO=(); HAVE_SUDO=1; return 0; fi
  command -v sudo >/dev/null 2>&1 || return 1
  SUDO=(sudo -n)
  if sudo -n true 2>/dev/null; then HAVE_SUDO=1; return 0; fi
  if is_tty; then
    info "Am nevoie de parola ta sudo (o singură dată) pentru auditd și pentru agent."
    if sudo -v; then HAVE_SUDO=1; return 0; fi
  fi
  return 1
}

kill_pid() {  # oprire curata: SIGTERM, apoi SIGKILL; incearca si sudo pentru procese root
  local pid="$1" i
  pid_alive "$pid" || return 0
  kill "$pid" 2>/dev/null || sudo -n kill "$pid" 2>/dev/null || { is_tty && sudo kill "$pid" 2>/dev/null; }
  for i in $(seq 1 25); do pid_alive "$pid" || return 0; sleep 0.2; done
  kill -9 "$pid" 2>/dev/null || sudo -n kill -9 "$pid" 2>/dev/null
  sleep 0.3
  ! pid_alive "$pid"
}

port_pid() {  # PID-ul care asculta pe $PORT (gol daca nu stim)
  local out=""
  if command -v ss >/dev/null 2>&1; then
    out="$(ss -ltnpH "sport = :$PORT" 2>/dev/null | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2)"
  fi
  if [ -z "$out" ] && command -v lsof >/dev/null 2>&1; then
    out="$(lsof -ti "tcp:$PORT" -sTCP:LISTEN 2>/dev/null | head -1)"
  fi
  echo "$out"
}
port_busy() {
  if command -v ss >/dev/null 2>&1; then
    [ -n "$(ss -ltnH "sport = :$PORT" 2>/dev/null)" ]
  else
    (exec 3<>"/dev/tcp/$HOST/$PORT") 2>/dev/null
  fi
}
is_honeyshare_backend() { api_get /api/ping | grep -q 'HoneyShare'; }

rotate_log() {
  local f="$1"
  if [ -f "$f" ] && [ "$(stat -c %s "$f" 2>/dev/null || echo 0)" -gt 5000000 ]; then mv -f "$f" "$f.1"; fi
}

# ---------- 1. mediu (venv + dependinte) ----------
ensure_venv() {
  command -v python3 >/dev/null 2>&1 || die "python3 nu este instalat (Kali: sudo apt install python3 python3-venv)."
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' || die "Am nevoie de Python 3.9 sau mai nou."

  if [ -n "${VIRTUAL_ENV:-}" ] && [ "$(readlink -f "$VIRTUAL_ENV")" != "$(readlink -f "$VENV")" ]; then
    warn "Ai activat alt venv ($VIRTUAL_ENV). Scriptul îl ignoră și folosește mereu $VENV."
  fi

  if [ ! -x "$PY" ]; then
    info "Creez mediul virtual $VENV ..."
    python3 -m venv "$VENV" || die "Nu pot crea venv. Pe Kali/Debian: sudo apt install python3-venv, apoi rulează din nou."
  fi

  local want have
  want="$(sha256sum "$ROOT/requirements.txt" | cut -d' ' -f1)"
  have="$(cat "$VENV/.requirements.sha256" 2>/dev/null || true)"
  if [ "$want" != "$have" ] || ! "$PY" -I -c 'import fastapi, uvicorn, watchdog, requests, dotenv, docx, reportlab, pydantic, faker' 2>/dev/null; then
    info "Instalez dependențele din requirements.txt (poate dura 1-2 minute prima dată) ..."
    if "$PY" -m pip install --disable-pip-version-check -q -r "$ROOT/requirements.txt"; then
      echo "$want" > "$VENV/.requirements.sha256"
    else
      die "pip install a eșuat (ai internet?). Încearcă manual: $PY -m pip install -r requirements.txt"
    fi
  fi
  ok "Mediu Python: $VENV"
}

# ---------- 2. verificare .env ----------
env_value() {  # valoarea unei variabile din .env (fara a executa fisierul)
  [ -f "$ENV_FILE" ] || return 0
  grep -E "^[[:space:]]*(export[[:space:]]+)?$1=" "$ENV_FILE" | tail -1 | sed -E "s/^[^=]*=//; s/[[:space:]]+#.*$//; s/^[\"']//; s/[\"']$//"
}
check_env() {
  if [ ! -f "$ENV_FILE" ]; then
    ok ".env lipsește: folosesc valorile implicite (e în regulă; model: .env.example)"
  else
    local hd bu
    hd="$(env_value HONEY_DIR)"; hd="${hd/#\~/$HOME}"
    if [ -n "$hd" ] && [ "$(readlink -f -m "$hd")" != "$(readlink -f -m "$HONEY_DIR")" ]; then
      warn ".env conține HONEY_DIR=$hd, dar backend-ul scrie în $HONEY_DIR."
      warn "  Scriptul îl ignoră (forțează $HONEY_DIR), dar șterge linia ca să nu te încurce la pornirea manuală:"
      warn "  sed -i '/^[[:space:]]*\\(export \\)\\?HONEY_DIR=/d' $ENV_FILE"
    fi
    bu="$(env_value BACKEND_URL)"
    if [ -n "$bu" ] && [ "${bu%/}" != "$API" ]; then
      warn ".env conține BACKEND_URL=$bu; scriptul trimite agentul către $API (backend local)."
    fi
    [ "$(env_value AUDITD | tr 'A-Z' 'a-z')" = "off" ] && warn ".env conține AUDITD=off: agentul nu va folosi auditd."
    ok ".env verificat"
  fi
  if [ -n "${HONEY_DIR_ENV_SHELL:-}" ] && [ "$(readlink -f -m "$HONEY_DIR_ENV_SHELL")" != "$(readlink -f -m "$HONEY_DIR")" ]; then
    warn "Variabila HONEY_DIR din shell ($HONEY_DIR_ENV_SHELL) e diferită; o ignor. (unset HONEY_DIR)"
  fi
}

telegram_line() {  # starea alertelor Telegram, din backend (NU afisam niciodata token-ul)
  local v; v="$(api_get /api/notifications/status | jfield telegram_configured)"
  case "$v" in
    True)  echo "configurate (TELEGRAM_BOT_TOKEN/CHAT_ID găsite)";;
    False) echo "neconfigurate (opțional: pune TELEGRAM_BOT_TOKEN și TELEGRAM_CHAT_ID în .env și rulează ./honeyshare.sh restart)";;
    *)     echo "necunoscut (backend fără /api/notifications/status)";;
  esac
}

# ---------- 3. procese ramase din alte taburi ----------
list_agent_pids() {  # procese python care ruleaza "-m agent.main"
  local p
  for p in $(pgrep -f -- '-m agent\.main' 2>/dev/null); do
    case "$(cat "/proc/$p/comm" 2>/dev/null)" in python*) echo "$p";; esac
  done
}
kill_stray_agents() {
  local own p; own="$(live_pid "$AGENT_PID" 'agent.main')"
  for p in $(list_agent_pids); do
    [ "$p" = "$own" ] && continue
    warn "Agent HoneyShare pornit manual (PID $p) — îl opresc ca să nu existe doi agenți."
    kill_pid "$p" || warn "Nu am putut opri PID $p (rulează: sudo kill $p)"
  done
}

# ---------- 4. backend ----------
SETSID=""; command -v setsid >/dev/null 2>&1 && SETSID="setsid"   # pentru browser

# Script rulat de "bash -c" (eventual prin sudo): porneste comanda detasata de terminal si scrie PID-ul real.
# sudo ramane in primul plan doar cat dureaza lansarea, deci timestamp-ul sudo (legat de terminal) functioneaza.
read -r -d '' DAEMONIZE <<'EOS'
logf=$1; pidf=$2; shift 2
rm -f "$pidf"
s=$(command -v setsid || true)
$s nohup bash -c 'echo $$ > "$0"; exec "$@"' "$pidf" "$@" >>"$logf" 2>&1 </dev/null &
EOS

RUNAS=()
spawn() {  # spawn <pidfile> <logfile> <workdir> <comanda...>   (prefixul RUNAS, ex. sudo -n, se aplica daca e setat)
  local pidf="$1" logf="$2" wd="$3"; shift 3
  rm -f "$pidf" 2>/dev/null
  ( cd "$wd" && ${RUNAS[@]+"${RUNAS[@]}"} bash -c "$DAEMONIZE" _ "$logf" "$pidf" "$@" )
}

start_backend() {
  local pid; pid="$(live_pid "$BACKEND_PID" 'uvicorn')"
  if [ -n "$pid" ] && is_honeyshare_backend; then
    ok "Backend deja pornit (PID $pid)"; return 0
  fi
  if [ -n "$pid" ]; then kill_pid "$pid"; fi   # proces blocat: il reporneste

  if port_busy; then
    if is_honeyshare_backend; then
      local other cwd; other="$(port_pid)"; cwd=""
      [ -n "$other" ] && cwd="$(readlink "/proc/$other/cwd" 2>/dev/null || true)"
      if [ -n "$other" ] && [ "$cwd" = "$ROOT/backend" ]; then
        echo "$other" > "$BACKEND_PID"
        ok "Backend deja pornit manual din acest proiect (PID $other) — îl preiau"; return 0
      fi
      err "Pe portul $PORT rulează deja un backend HoneyShare care NU e din $ROOT/backend"
      err "  (PID ${other:-necunoscut}, director: ${cwd:-necunoscut}). Probabil un tab vechi / alt proiect."
      err "  Oprește-l:  kill ${other:-<PID>}     (PID-ul îl vezi cu: ss -ltnp | grep :$PORT)  apoi rulează din nou."
      return 1
    fi
    err "Portul $PORT este ocupat de alt program. Vezi: ss -ltnp | grep :$PORT  (sau pornește cu HONEYSHARE_PORT=5001 ./honeyshare.sh start)"
    return 1
  fi

  rotate_log "$BACKEND_LOG"
  printf '\n===== pornire backend %s =====\n' "$(date '+%F %T')" >> "$BACKEND_LOG"
  info "Pornesc backend-ul (uvicorn pe $HOST:$PORT) ..."
  local public="${HONEYSHARE_PUBLIC_URL:-$API}"
  RUNAS=()
  spawn "$BACKEND_PID" "$BACKEND_LOG" "$ROOT/backend" \
    env "HONEYSHARE_PUBLIC_URL=$public" PYTHONUNBUFFERED=1 \
    "$PY" -m uvicorn main:app --host "$HOST" --port "$PORT"

  local i
  for i in $(seq 1 60); do
    if api_get /api/health >/dev/null; then ok "Backend răspunde la /api/health ($API)"; return 0; fi
    sleep 0.5
    if ! pid_alive "$(read_pid "$BACKEND_PID")" && [ "$i" -gt 3 ]; then break; fi
  done
  err "Backend-ul nu a pornit. Ultimele linii din $BACKEND_LOG:"
  tail -n 15 "$BACKEND_LOG" >&2
  return 1
}


# ---------- HoneyAI (AI local prin Ollama; fara Ollama -> Faker) ----------
ollama_url()   { local u; u="$(env_value OLLAMA_URL)"; echo "${u:-http://127.0.0.1:11434}"; }
ollama_model() { local m; m="$(env_value HONEYAI_OLLAMA_MODEL)"; echo "${m:-llama3.2:3b}"; }
ollama_up()    { curl -fsS --noproxy '*' --max-time 3 "$(ollama_url)/api/tags" 2>/dev/null; }

honeyai_ollama() {  # porneste `ollama serve` in fundal daca e instalat si nu ruleaza
  if ollama_up >/dev/null; then ok "Ollama răspunde la $(ollama_url)"; else
    if ! command -v ollama >/dev/null 2>&1; then
      warn "Ollama nu e instalat: HoneyAI folosește Faker (fără AI). Instalare (o dată, cu internet): curl -fsSL https://ollama.com/install.sh | sh"
      return 1
    fi
    mkdir -p "$RUN_DIR"
    info "Pornesc Ollama (ollama serve) ..."
    ( cd "$ROOT" && nohup ollama serve >>"$OLLAMA_LOG" 2>&1 & echo $! > "$OLLAMA_PID" )
    local i; for i in $(seq 1 30); do ollama_up >/dev/null && break; sleep 0.5; done
    ollama_up >/dev/null || { err "Ollama nu a pornit. Vezi $OLLAMA_LOG (poate rula deja ca serviciu systemd: systemctl status ollama)"; return 1; }
    ok "Ollama pornit"
  fi
  if ! ollama_up | grep -q "\"$(ollama_model)\""; then
    warn "Modelul $(ollama_model) nu e descărcat. Rulează o dată (cu internet): ollama pull $(ollama_model)"
    return 1
  fi
  ok "Model AI disponibil: $(ollama_model)"
}

cmd_honeyai() {
  local sub="${1:-status}"
  case "$sub" in
    status)
      printf '%s\n' "${C_BOLD}== HoneyAI ==${C_X}"
      if ollama_up >/dev/null; then ok "Ollama    : răspunde ($(ollama_url)), model dorit: $(ollama_model)"
      else warn "Ollama    : nu răspunde -> generare cu Faker (./honeyshare.sh honeyai ollama îl pornește)"; fi
      if is_honeyshare_backend; then
        api_get /api/honeyai/status | pyj 'import sys,json; d=json.load(sys.stdin); print("     Backend   : generator efectiv =", d["llm"]["effective"], "| capcane HoneyAI active:", d["active_traps"], "/", d["max_traps"], "| profil:", d["profile"]["domain"])' 2>/dev/null \
          || warn "Backend-ul nu are /api/honeyai/status (versiune veche?)"
      else warn "Backend oprit (./honeyshare.sh start)"; fi;;
    ollama) honeyai_ollama;;
    run)
      is_honeyshare_backend || die "Backend-ul nu rulează. Pornește-l: ./honeyshare.sh start"
      ensure_venv
      honeyai_ollama || true
      info "Rulez un ciclu HoneyAI (poate dura câteva zeci de secunde: așteaptă confirmarea HoneyHealth) ..."
      ( cd "$ROOT" && BACKEND_URL="$API" HONEYAI_BACKEND_URL="$API" "$PY" -m honeyai.run --trigger cli )
      printf '%s\n' "  Vezi rezultatul în dashboard: panoul „HoneyAI”  ($URL)";;
    *) die "Folosește: ./honeyshare.sh honeyai [status|ollama|run]";;
  esac
}

# ---------- 5. documente-capcana ----------
ensure_docs() {
  local n; n="$(api_get /api/documents | jlen)"
  if [ -z "$n" ]; then err "Nu pot citi /api/documents"; return 1; fi
  if [ "$n" -eq 0 ]; then
    info "Baza de date nu are documente: creez documentele-capcană de demo ..."
    local spec name dept typ
    for spec in "${DEMO_DOCS[@]}"; do
      IFS='|' read -r name dept typ <<< "$spec"
      if api_post /api/documents "{\"name\":\"$name\",\"department\":\"$dept\",\"file_type\":\"$typ\"}" >/dev/null; then
        ok "  creat $name.$typ ($dept)"
      else
        warn "  nu am putut crea $name.$typ"
      fi
    done
  else
    ok "Documente-capcană în baza de date: $n (nu creez altele)"
  fi
  check_honeyfiles_consistency
}
check_honeyfiles_consistency() {  # DB vs. fisiere pe disc
  local report
  report="$(api_get /api/documents | HF_DIR="$HONEY_DIR" pyj '
import sys, json, os
d = os.environ["HF_DIR"]
docs = json.load(sys.stdin)
names = {x["filename"] for x in docs}
missing = sorted(n for n in names if not os.path.exists(os.path.join(d, n)))
extra = sorted(f for f in (os.listdir(d) if os.path.isdir(d) else [])
               if f not in names and not f.startswith("_selftest") and f != ".registry.json" and not f.endswith(".tmp"))
if missing: print("MISSING " + ", ".join(missing))
if extra: print("EXTRA " + ", ".join(extra))
' 2>/dev/null)"
  local line
  while IFS= read -r line; do
    case "$line" in
      MISSING*) warn "Documente din baza de date fără fișier pe disc: ${line#MISSING }"
                warn "  Cel mai probabil ai șters data/honeyfiles. Soluție: ./honeyshare.sh reset  apoi  ./honeyshare.sh start";;
      EXTRA*)   warn "Fișiere în data/honeyfiles necunoscute backend-ului (vechi?): ${line#EXTRA }"
                warn "  Dacă nu le vrei: ./honeyshare.sh reset";;
    esac
  done <<< "$report"
}

# ---------- 6. auditd ----------
AUDITD_STATE="dezactivat"   # dezactivat | configurat | indisponibil
rule_loaded() { "${SUDO[@]}" auditctl -l 2>/dev/null | grep -F -- "-w $HONEY_DIR " | grep -q honeyshare; }
setup_auditd() {
  [ "$NO_AUDITD" -eq 1 ] && { AUDITD_STATE="dezactivat"; info "auditd sărit (--no-auditd): agentul folosește doar inotify."; return 0; }
  if ! ensure_sudo; then
    AUDITD_STATE="indisponibil"
    warn "Nu am sudo non-interactiv: continui fără auditd (username/process_name vor fi null). Rulează scriptul dintr-un terminal normal ca să poți introduce parola."
    return 0
  fi
  if ! "${SUDO[@]}" bash -c 'command -v auditctl >/dev/null 2>&1 || [ -x /usr/sbin/auditctl ]'; then
    if [ "${HONEYSHARE_INSTALL_AUDITD:-0}" = "1" ]; then :
    elif is_tty; then
      read -r -p "auditd nu e instalat. Îl instalez acum cu apt (necesită internet)? [d/N] " a
      case "$a" in d|D|da|DA|y|Y) ;; *) AUDITD_STATE="indisponibil"; warn "Continui fără auditd."; return 0;; esac
    else
      AUDITD_STATE="indisponibil"; warn "auditd nu e instalat; continui fără el (HONEYSHARE_INSTALL_AUDITD=1 îl instalează automat)."; return 0
    fi
  fi
  local inode_now inode_old; inode_now="$(stat -c %i "$HONEY_DIR" 2>/dev/null)"; inode_old="$(cat "$INODE_FILE" 2>/dev/null || true)"
  if rule_loaded && [ "$inode_now" = "$inode_old" ]; then
    AUDITD_STATE="configurat"; ok "auditd: regula 'honeyshare' pentru $HONEY_DIR e deja activă"; return 0
  fi
  info "Configurez auditd (regulă pentru $HONEY_DIR) ..."
  if "${SUDO[@]}" bash "$ROOT/agent/setup_auditd.sh" "$HONEY_DIR" > "$AUDITD_LOG" 2>&1; then
    echo "$inode_now" > "$INODE_FILE"; AUDITD_STATE="configurat"; ok "auditd configurat (log: $AUDITD_LOG)"
  else
    AUDITD_STATE="indisponibil"
    warn "Configurarea auditd a eșuat — continui doar cu inotify. Ultimele linii din $AUDITD_LOG:"
    tail -n 6 "$AUDITD_LOG" >&2
  fi
}

# ---------- 7. agent ----------
AGENT_MODE="inotify"
start_agent() {
  kill_stray_agents
  local pid; pid="$(live_pid "$AGENT_PID" 'agent.main')"
  if [ -n "$pid" ]; then ok "Agent deja pornit (PID $pid)"; return 0; fi

  rotate_log "$AGENT_LOG"
  printf '\n===== pornire agent %s =====\n' "$(date '+%F %T')" >> "$AGENT_LOG"
  local envs=("HONEY_DIR=$HONEY_DIR" "BACKEND_URL=$API" "NO_PROXY=$NO_PROXY" "no_proxy=$NO_PROXY" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1)
  local args=()
  RUNAS=()
  if [ "$AUDITD_STATE" = "configurat" ]; then
    RUNAS=("${SUDO[@]}"); AGENT_MODE="inotify+auditd"
  else
    args=(--no-auditd); AGENT_MODE="inotify"
  fi
  info "Pornesc agentul ($AGENT_MODE) ..."
  spawn "$AGENT_PID" "$AGENT_LOG" "$ROOT" env "${envs[@]}" "$PY" -m agent.main ${args[@]+"${args[@]}"}
  RUNAS=()

  local i st
  for i in $(seq 1 60); do
    sleep 0.5
    st="$(api_get /api/health | jfield agent_status)"
    if [ "$st" = "ONLINE" ] && pid_alive "$(read_pid "$AGENT_PID")"; then ok "Agent ONLINE (heartbeat primit)"; return 0; fi
    if [ "$i" -gt 6 ] && ! pid_alive "$(read_pid "$AGENT_PID")"; then break; fi
  done
  err "Agentul nu a devenit ONLINE. Ultimele linii din $AGENT_LOG:"
  tail -n 15 "$AGENT_LOG" >&2
  return 1
}
auditd_runtime() {  # ce a spus agentul de fapt despre auditd
  grep -E 'auditd (ACTIV|INACTIV)' "$AGENT_LOG" 2>/dev/null | tail -1 | sed -E 's/^[0-9: ,-]+ (INFO|WARNING|ERROR) //'
}

# ---------- browser ----------
open_browser() {
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then info "Fără ecran grafic: deschide manual $URL"; return 0; fi
  if [ "$(id -u)" -eq 0 ]; then info "Rulezi ca root: deschide manual $URL în browser"; return 0; fi
  local b
  for b in firefox firefox-esr xdg-open sensible-browser; do
    if command -v "$b" >/dev/null 2>&1; then
      ( $SETSID nohup "$b" "$URL" >/dev/null 2>&1 < /dev/null & )
      ok "Deschid $b la $URL"; return 0
    fi
  done
  info "Nu găsesc un browser; deschide manual $URL"
}

# ---------- comenzi ----------
NO_AUDITD=0; NO_BROWSER=0; NO_DOCS=0; WITH_HONEYAI=0

cmd_start() {
  local arg
  for arg in "$@"; do
    case "$arg" in
      --no-auditd) NO_AUDITD=1;; --no-browser) NO_BROWSER=1;; --no-docs) NO_DOCS=1;; --honeyai) WITH_HONEYAI=1;;
      *) die "Opțiune necunoscută pentru start: $arg";;
    esac
  done
  [ "${HONEYSHARE_NO_BROWSER:-0}" = "1" ] && NO_BROWSER=1
  [ "${HONEYSHARE_NO_AUDITD:-0}" = "1" ] && NO_AUDITD=1

  printf '%s\n' "${C_BOLD}== HoneyShare: pornire ==${C_X}  ($ROOT)"
  [ "$(id -u)" -eq 0 ] && warn "Rulezi ca root. Mai bine rulează ca utilizator normal (scriptul cere sudo singur unde are nevoie)."
  mkdir -p "$RUN_DIR" "$HONEY_DIR" || die "Nu pot crea $RUN_DIR / $HONEY_DIR"
  ensure_venv
  check_env
  local fresh_backend=1
  [ -n "$(live_pid "$BACKEND_PID" uvicorn)" ] && fresh_backend=0
  start_backend || exit 1
  [ "$NO_DOCS" -eq 0 ] && { ensure_docs || exit 1; }
  setup_auditd
  start_agent || exit 1
  if [ "$WITH_HONEYAI" -eq 1 ]; then
    honeyai_ollama || true
    ( cd "$ROOT" && BACKEND_URL="$API" HONEYAI_BACKEND_URL="$API" "$PY" -m honeyai.run --trigger cli ) || warn "Ciclul HoneyAI a eșuat (vezi mesajele de mai sus)"
  fi
  [ "$NO_BROWSER" -eq 0 ] && [ "$fresh_backend" -eq 1 ] && open_browser
  echo
  print_summary
}

cmd_stop() {
  mkdir -p "$RUN_DIR"
  local pid stopped=0
  pid="$(live_pid "$AGENT_PID" 'agent.main')"
  if [ -n "$pid" ]; then kill_pid "$pid" && ok "Agent oprit (PID $pid)" || err "Nu am putut opri agentul PID $pid (sudo kill $pid)"; stopped=1; fi
  local p
  for p in $(list_agent_pids); do
    warn "Agent HoneyShare pornit manual (PID $p) — îl opresc"; kill_pid "$p" && stopped=1
  done
  pid="$(live_pid "$BACKEND_PID" 'uvicorn')"
  if [ -n "$pid" ]; then kill_pid "$pid" && ok "Backend oprit (PID $pid)" || err "Nu am putut opri backend-ul PID $pid"; stopped=1; fi
  rm -f "$AGENT_PID" "$BACKEND_PID" 2>/dev/null
  pid="$(live_pid "$OLLAMA_PID" 'ollama')"   # doar Ollama pornit de noi (nu serviciul systemd al sistemului)
  if [ -n "$pid" ]; then kill_pid "$pid" && ok "Ollama oprit (PID $pid)"; stopped=1; fi
  rm -f "$OLLAMA_PID" 2>/dev/null
  if port_busy; then
    local other cwd; other="$(port_pid)"; cwd="$(readlink "/proc/${other:-0}/cwd" 2>/dev/null || true)"
    if [ -n "$other" ] && [ "$cwd" = "$ROOT/backend" ]; then
      warn "Backend pornit manual din acest proiect (PID $other) — îl opresc"; kill_pid "$other" && stopped=1
    else
      warn "Portul $PORT rămâne ocupat de alt proces (PID ${other:-?}, nu e din acest proiect) — nu l-am atins."
    fi
  fi
  [ "$stopped" -eq 0 ] && info "Nimic de oprit: HoneyShare nu rula."
  info "Regula auditd rămâne instalată (nu deranjează). Datele rămân în data/ (șterge-le cu: ./honeyshare.sh reset)."
}

cmd_status() {
  local bpid apid bok=0 st prot docs inc
  bpid="$(live_pid "$BACKEND_PID" uvicorn)"; apid="$(live_pid "$AGENT_PID" 'agent.main')"
  printf '%s\n' "${C_BOLD}== HoneyShare: stare ==${C_X}"
  if is_honeyshare_backend; then
    bok=1
    [ -z "$bpid" ] && bpid="$(port_pid)"
    ok "Backend    : pornit (PID ${bpid:-?}) — $URL"
  else
    err "Backend    : oprit"
  fi
  local rc=0
  if [ "$bok" -eq 1 ]; then
    st="$(api_get /api/health | jfield agent_status)"; prot="$(api_get /api/health | jfield protection_status)"
    docs="$(api_get /api/documents | jlen)"; inc="$(api_get /api/incidents | jlen)"
    if [ -n "$apid" ] && [ "$st" = "ONLINE" ]; then ok "Agent      : ONLINE (PID $apid)"
    elif [ -n "$apid" ]; then warn "Agent      : proces pornit (PID $apid), dar backend-ul îl vede $st"; rc=1
    else err "Agent      : oprit (backend-ul îl vede ${st:-necunoscut})"; rc=1; fi
    printf '%s\n' "     Protecție  : ${prot:-?}   Documente: ${docs:-?}   Incidente: ${inc:-?}"
  else
    [ -n "$apid" ] && warn "Agent      : proces pornit (PID $apid), dar fără backend" || err "Agent      : oprit"
    rc=1
  fi
  [ "$bok" -eq 1 ] && printf '%s\n' "     Telegram   : $(telegram_line)"
  local au; au="$(auditd_runtime)"; [ -n "$au" ] && printf '%s\n' "     auditd     : $au"
  printf '%s\n' "     Loguri     : $BACKEND_LOG | $AGENT_LOG"
  printf '%s\n' "     Fișiere    : $HONEY_DIR ($(find "$HONEY_DIR" -maxdepth 1 -type f ! -name '.*' ! -name '_selftest*' 2>/dev/null | wc -l) fișiere)"
  [ "$bok" -eq 1 ] && check_honeyfiles_consistency
  local own; for own in $(list_agent_pids); do
    [ "$own" != "$apid" ] && warn "Agent străin pornit manual: PID $own (./honeyshare.sh stop îl oprește)"
  done
  return $rc
}

print_summary() {
  local prot docs inc au
  prot="$(api_get /api/health | jfield protection_status)"; docs="$(api_get /api/documents | jlen)"; inc="$(api_get /api/incidents | jlen)"
  au="$(auditd_runtime)"
  printf '%s\n' "${C_BOLD}${C_G}HoneyShare rulează.${C_X}"
  printf '%s\n' "  Dashboard : ${C_BOLD}$URL${C_X}"
  printf '%s\n' "  Backend   : PID $(read_pid "$BACKEND_PID")   log: $BACKEND_LOG"
  case "$au" in *INACTIV*) AGENT_MODE="inotify; auditd inactiv";; esac
  printf '%s\n' "  Agent     : PID $(read_pid "$AGENT_PID") ($AGENT_MODE)   log: $AGENT_LOG"
  [ -n "$au" ] && printf '%s\n' "  auditd    : $au"
  printf '%s\n' "  Documente : ${docs:-?} în $HONEY_DIR    Incidente: ${inc:-?}"
  printf '%s\n' "  Telegram  : $(telegram_line)"
  printf '%s\n' "  Protecție : ${prot:-?}  ${C_D}(devine VERIFIED după „Run Health Test” în dashboard)${C_X}"
  echo
  printf '%s\n' "  ./honeyshare.sh demo     rulează scenariul de demo      ./honeyshare.sh status   starea curentă"
  printf '%s\n' "  ./honeyshare.sh stop     oprește tot                    ./honeyshare.sh logs     urmărește logurile"
  printf '%s\n' "  ./honeyshare.sh reset    curăță baza și documentele (cu confirmare)"
}

cmd_reset() {
  local yes=0 a
  for a in "$@"; do case "$a" in --yes|-y) yes=1;; *) die "Opțiune necunoscută pentru reset: $a";; esac; done
  [ "$HONEY_DIR" = "$ROOT/data/honeyfiles" ] || die "Cale neașteptată pentru honeyfiles: $HONEY_DIR"
  local nfiles; nfiles="$(find "$HONEY_DIR" -mindepth 1 2>/dev/null | wc -l)"
  echo "Vor fi ȘTERSE:"
  echo "  - baza de date  $DB_FILE (+ fișierele -wal/-shm)  [documente, evenimente, incidente, teste]"
  echo "  - conținutul    $HONEY_DIR  ($nfiles intrări)"
  echo "Logurile din .run/ și regula auditd rămân. HoneyShare va fi oprit."
  if [ "$yes" -ne 1 ]; then
    is_tty || die "Fără terminal interactiv: folosește  ./honeyshare.sh reset --yes"
    read -r -p "Scrie 'da' pentru confirmare: " a
    [ "$a" = "da" ] || { info "Anulat. Nu am șters nimic."; return 0; }
  fi
  cmd_stop
  rm -f "$DB_FILE" "$DB_FILE-wal" "$DB_FILE-shm" "$DB_FILE-journal"
  # golim folderul, dar PASTRAM folderul (auditd urmareste inode-ul lui)
  if [ -d "$HONEY_DIR" ]; then
    find "$HONEY_DIR" -mindepth 1 -delete 2>/dev/null || sudo -n find "$HONEY_DIR" -mindepth 1 -delete 2>/dev/null || \
      warn "Nu am putut șterge tot din $HONEY_DIR (fișiere root?). Încearcă: sudo find $HONEY_DIR -mindepth 1 -delete"
  fi
  ok "Reset făcut. Pornește curat cu:  ./honeyshare.sh start"
}

cmd_demo() {
  if ! is_honeyshare_backend || [ -z "$(live_pid "$AGENT_PID" 'agent.main')" ]; then
    info "HoneyShare nu rulează complet: îl pornesc mai întâi."
    cmd_start || exit 1
    echo
  fi
  printf '%s\n' "${C_BOLD}== Demo HoneyShare (Detect → Verify → Understand → Respond) ==${C_X}"
  local agent_id; agent_id="$(api_get /api/agents | pyj 'import sys,json; a=[x for x in json.load(sys.stdin) if x.get("status")=="ONLINE"]; print(a[0]["agent_id"] if a else "")')"
  [ -n "$agent_id" ] || die "Niciun agent ONLINE. Vezi ./honeyshare.sh status"

  info "1/3 VERIFY — pornesc un HoneyHealth test pentru $agent_id (eveniment marcat ca test, nu devine incident)"
  api_post /api/health/test "{\"agent_id\":\"$agent_id\"}" >/dev/null || die "Nu pot porni testul Health"
  local i res=""
  for i in $(seq 1 45); do
    res="$(api_get /api/health | jfield last_test_status)"
    [ "$res" = "passed" ] || [ "$res" = "failed" ] && break
    sleep 1
  done
  if [ "$res" = "passed" ]; then ok "Health test: PASSED — protecție: $(api_get /api/health | jfield protection_status)"
  else warn "Health test: ${res:-fără rezultat}. Vezi $AGENT_LOG"; fi

  info "2/3 DETECT — citesc un document-capcană (acces controlat, fișier fictiv)"
  local before target after
  before="$(api_get /api/incidents | jlen)"
  target="$(api_get /api/documents | pyj '
import sys, json
docs = json.load(sys.stdin)
pick = [d["filename"] for d in docs if d["filename"].startswith("Employee_Salaries")] or [d["filename"] for d in docs]
print(pick[0] if pick else "")')"
  [ -n "$target" ] && [ -f "$HONEY_DIR/$target" ] || die "Nu găsesc un document-capcană pe disc (încearcă ./honeyshare.sh reset și start)."
  cat "$HONEY_DIR/$target" > /dev/null
  ok "  cat $HONEY_DIR/$target"
  for i in $(seq 1 20); do
    after="$(api_get /api/incidents | jlen)"
    [ "${after:-0}" -gt "${before:-0}" ] && break
    sleep 1
  done
  info "3/3 UNDERSTAND — cel mai recent incident"
  api_get /api/incidents | pyj '
import sys, json
inc = json.load(sys.stdin)
if not inc:
    print("  (niciun incident încă — dacă inotify nu a raportat deschiderea, încearcă:  echo >> fișier)")
else:
    i = inc[0]
    print("  incident #%s  severitate=%s  scor=%s  evenimente=%s  status=%s" % (i["incident_id"], i["severity"], i["risk_score"], i["event_count"], i["status"]))
    print("  " + str(i["summary"]))'
  echo
  echo "Continuă în dashboard ($URL): deschide incidentul → „De ce acest scor”, recomandare, apoi Resolve."
  echo "Pas manual de integritate (face protecția DEGRADED, deci nu îl rulez eu):"
  echo "  echo x >> $HONEY_DIR/$target"
  echo "Offline: ./honeyshare.sh stop  (după 20 s starea devine OFFLINE)."
}

cmd_logs() {
  case "${1:-both}" in
    backend) tail -n 40 -f "$BACKEND_LOG";;
    agent)   tail -n 40 -f "$AGENT_LOG";;
    both)    tail -n 20 -f "$BACKEND_LOG" "$AGENT_LOG";;
    *) die "Folosește: logs [backend|agent]";;
  esac
}

usage() { sed -n '2,23p' "$SELF" | sed 's/^# \{0,1\}//'; }

CMD="${1:-}"; [ $# -gt 0 ] && shift
case "$CMD" in
  start)  cmd_start "$@";;
  stop)   cmd_stop;;
  status) cmd_status;;
  reset)  cmd_reset "$@";;
  demo)   cmd_demo;;
  open)   open_browser;;
  logs)   cmd_logs "$@";;
  honeyai) cmd_honeyai "$@";;
  restart) cmd_stop; cmd_start "$@";;
  ""|-h|--help|help) usage;;
  *) err "Comandă necunoscută: $CMD"; usage; exit 2;;
esac
