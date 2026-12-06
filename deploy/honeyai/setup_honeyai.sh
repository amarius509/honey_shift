#!/usr/bin/env bash
# HoneyAI - instalare "cu permisiuni restrânse" pe Kali/Debian. Rulează O SINGURĂ DATĂ, ca root:
#
#   sudo ./deploy/honeyai/setup_honeyai.sh [--dry-run] [--firewall] [--allow-anthropic] [--uninstall]
#
# Ce face:
#   1. creează utilizatorul de sistem `honeyai`: fără shell de login, fără home, FĂRĂ sudo
#   2. copiază DOAR pachetul honeyai/ în /opt/honeyai/app (proprietar root: `honeyai` îl poate citi, nu modifica)
#      și creează /opt/honeyai/venv cu requests, Faker, python-dotenv
#   3. creează /etc/honeyai/honeyai.env (0640 root:honeyai) cu o cheie API proprie HONEYAI_API_KEY
#      (aceeași cheie se adaugă în .env-ul proiectului, ca backend-ul să o recunoască)
#   4. creează /var/log/honeyai (singurul loc unde scrie `honeyai`: propriul jurnal text)
#   5. instalează cron: duminică 03:00, ca utilizatorul `honeyai`  ->  /etc/cron.d/honeyai
#   6. --firewall: reguli iptables pentru uid `honeyai`: doar localhost:5000 (backend) și localhost:11434 (Ollama);
#      cu --allow-anthropic și HTTPS (443) pentru ANTHROPIC_API_KEY. Regulile NU sunt persistente la repornire.
#
# Important: fișierele-capcană le scrie backend-ul (POST /api/documents), nu `honeyai`.
# Deci `honeyai` nu are acces de scriere în folderul de capcane (mai strict decât „scrie doar acolo”).
# Doar mediu autorizat, doar fișiere fictive.
set -euo pipefail

DRY=0; FIREWALL=0; ANTHROPIC=0; UNINSTALL=0
for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1;; --firewall) FIREWALL=1;; --allow-anthropic) ANTHROPIC=1;; --uninstall) UNINSTALL=1;;
    -h|--help) sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0;;
    *) echo "Opțiune necunoscută: $a" >&2; exit 2;;
  esac
done

SELF="$(readlink -f "${BASH_SOURCE[0]}")"
PROJECT="$(dirname "$(dirname "$(dirname "$SELF")")")"
USER_NAME="honeyai"
APP_DIR="/opt/honeyai/app"
VENV_DIR="/opt/honeyai/venv"
ETC_DIR="/etc/honeyai"
ENV_FILE="$ETC_DIR/honeyai.env"
LOG_DIR="/var/log/honeyai"
CRON_FILE="/etc/cron.d/honeyai"
PROJECT_ENV="$PROJECT/.env"
BACKEND_PORT="${HONEYSHARE_PORT:-5000}"
OLLAMA_PORT=11434

run() {  # afișează comanda; o execută doar fără --dry-run
  echo "+ $*"
  [ "$DRY" -eq 1 ] || "$@"
}

if [ "$DRY" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
  echo "Rulează cu sudo (sau încearcă mai întâi cu --dry-run, care nu are nevoie de root)." >&2
  exit 1
fi

firewall_rules() {  # $1 = A (adaugă) sau D (șterge)
  local op="$1"
  iptables -"$op" OUTPUT -m owner --uid-owner "$USER_NAME" -o lo -p tcp --dport "$BACKEND_PORT" -j ACCEPT
  iptables -"$op" OUTPUT -m owner --uid-owner "$USER_NAME" -o lo -p tcp --dport "$OLLAMA_PORT" -j ACCEPT
  [ "$ANTHROPIC" -eq 1 ] && iptables -"$op" OUTPUT -m owner --uid-owner "$USER_NAME" -p tcp --dport 443 -j ACCEPT
  iptables -"$op" OUTPUT -m owner --uid-owner "$USER_NAME" -j REJECT
}

if [ "$UNINSTALL" -eq 1 ]; then
  echo "== Dezinstalare HoneyAI =="
  run rm -f "$CRON_FILE"
  if command -v iptables >/dev/null 2>&1; then
    for _ in 1 2 3; do (firewall_rules D 2>/dev/null || true); done
  fi
  run rm -rf /opt/honeyai "$ETC_DIR"
  id "$USER_NAME" >/dev/null 2>&1 && run userdel "$USER_NAME"
  echo "Rămân: $LOG_DIR (jurnale) și HONEYAI_API_KEY din $PROJECT_ENV (șterge-l manual dacă vrei)."
  exit 0
fi

echo "== HoneyAI: instalare (proiect: $PROJECT) =="

# 1. utilizator fără privilegii
if id "$USER_NAME" >/dev/null 2>&1; then
  echo "Utilizatorul $USER_NAME există deja."
else
  run useradd --system --no-create-home --shell /usr/sbin/nologin --user-group "$USER_NAME"
fi
if id -nG "$USER_NAME" 2>/dev/null | tr ' ' '\n' | grep -qxE 'sudo|wheel|adm|root'; then
  echo "EROARE: $USER_NAME este în grup privilegiat (sudo/wheel/adm/root). Scoate-l: gpasswd -d $USER_NAME sudo" >&2
  exit 1
fi

# 2. cod + venv (proprietar root, citibil de honeyai)
[ -d "$PROJECT/honeyai" ] || { echo "Nu găsesc $PROJECT/honeyai" >&2; exit 1; }
run install -d -m 0755 -o root -g root /opt/honeyai "$APP_DIR"
run rm -rf "$APP_DIR/honeyai"
run cp -r "$PROJECT/honeyai" "$APP_DIR/honeyai"
run find "$APP_DIR" -name '__pycache__' -prune -exec rm -rf {} +
run chown -R root:root /opt/honeyai
run chmod -R go-w,a+rX /opt/honeyai
if [ ! -x "$VENV_DIR/bin/python" ]; then
  run python3 -m venv "$VENV_DIR"
fi
run "$VENV_DIR/bin/python" -m pip install --disable-pip-version-check -q requests Faker python-dotenv

# 3. cheie API proprie (limitată prin backend: doar creare documente + statistici de atingere)
run install -d -m 0750 -o root -g "$USER_NAME" "$ETC_DIR"
KEY=""
if [ -f "$ENV_FILE" ]; then
  KEY="$(grep -E '^HONEYAI_API_KEY=' "$ENV_FILE" | tail -1 | cut -d= -f2- || true)"
fi
if [ -z "$KEY" ] && [ -f "$PROJECT_ENV" ]; then
  KEY="$(grep -E '^HONEYAI_API_KEY=' "$PROJECT_ENV" | tail -1 | cut -d= -f2- || true)"
fi
if [ -z "$KEY" ]; then
  KEY="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
  echo "Am generat o cheie HoneyAI nouă (nu o afișez)."
fi
if [ "$DRY" -eq 0 ]; then
  {
    echo "# generat de setup_honeyai.sh - doar root și grupul honeyai pot citi acest fișier"
    echo "HONEYAI_API_KEY=$KEY"
    echo "HONEYAI_BACKEND_URL=http://127.0.0.1:$BACKEND_PORT"
    # profilul firmei și setările HoneyAI se copiază din .env-ul proiectului (NU și cheile altor servicii)
    if [ -f "$PROJECT_ENV" ]; then
      grep -E '^(HONEYAI_(COMPANY_NAME|COMPANY_DOMAIN|DEPARTMENTS|SECTOR|LLM|OLLAMA_MODEL|MAX_TRAPS|REPLACE_FRACTION|MIN_AGE_DAYS|VERIFY_TIMEOUT)|OLLAMA_URL)=' "$PROJECT_ENV" || true
    fi
    if [ "$ANTHROPIC" -eq 1 ]; then echo "# pentru Claude API (opțional) adaugă aici: ANTHROPIC_API_KEY=..."; fi
  } > "$ENV_FILE"
  chown root:"$USER_NAME" "$ENV_FILE"; chmod 0640 "$ENV_FILE"
  # backend-ul trebuie să cunoască aceeași cheie (se citește din .env-ul proiectului)
  if [ -f "$PROJECT_ENV" ] && grep -qE '^HONEYAI_API_KEY=' "$PROJECT_ENV"; then
    echo "HONEYAI_API_KEY există deja în $PROJECT_ENV."
  else
    OWNER="$(stat -c %U "$PROJECT" 2>/dev/null || echo root)"
    printf '\nHONEYAI_API_KEY=%s\n' "$KEY" >> "$PROJECT_ENV"
    chown "$OWNER" "$PROJECT_ENV"; chmod 0600 "$PROJECT_ENV"
    echo "Am adăugat HONEYAI_API_KEY în $PROJECT_ENV. Repornește backend-ul: ./honeyshare.sh restart"
  fi
else
  echo "+ (scriu $ENV_FILE cu cheia HoneyAI, 0640 root:$USER_NAME, și adaug cheia în $PROJECT_ENV)"
fi

# 4. jurnal propriu
run install -d -m 0750 -o "$USER_NAME" -g "$USER_NAME" "$LOG_DIR"

# 5. cron: duminică 03:00
CRON_LINE="0 3 * * 0 $USER_NAME cd $APP_DIR && HONEYAI_ENV_FILE=$ENV_FILE $VENV_DIR/bin/python -m honeyai.run --trigger cron >> $LOG_DIR/honeyai.log 2>&1"
if [ "$DRY" -eq 0 ]; then
  printf '# HoneyAI: rotire săptămânală a capcanelor (duminică 03:00)\nSHELL=/bin/sh\nPATH=/usr/local/bin:/usr/bin:/bin\n%s\n' "$CRON_LINE" > "$CRON_FILE"
  chmod 0644 "$CRON_FILE"
else
  echo "+ (scriu $CRON_FILE)"; echo "  $CRON_LINE"
fi
command -v crond >/dev/null 2>&1 || command -v cron >/dev/null 2>&1 || echo "ATENȚIE: cron nu e instalat. Kali: sudo apt install cron && sudo systemctl enable --now cron"

# 6. firewall (opțional)
if [ "$FIREWALL" -eq 1 ]; then
  if command -v iptables >/dev/null 2>&1 || [ "$DRY" -eq 1 ]; then
    echo "Reguli iptables pentru uid $USER_NAME (nepersistente):"
    if [ "$DRY" -eq 1 ]; then
      echo "  ACCEPT lo:$BACKEND_PORT, lo:$OLLAMA_PORT$([ "$ANTHROPIC" -eq 1 ] && echo ", tcp/443"); REJECT restul"
    else
      firewall_rules D 2>/dev/null || true   # curăță o instalare anterioară
      firewall_rules A
    fi
  else
    echo "iptables lipsește: sudo apt install iptables" >&2
  fi
fi

cat <<EOF

Gata$([ "$DRY" -eq 1 ] && echo " (simulare, nimic nu s-a modificat)").
Verifică (ca utilizatorul honeyai, fără să ceri parole):
  sudo -u $USER_NAME $VENV_DIR/bin/python -I -c 'import sys; sys.path.insert(0, "$APP_DIR"); import honeyai.run as r; r.main(["--status"])'
Rulează acum, ca honeyai:
  sudo -u $USER_NAME env HONEYAI_ENV_FILE=$ENV_FILE sh -c 'cd $APP_DIR && $VENV_DIR/bin/python -m honeyai.run --trigger cli'
Cron: $CRON_FILE   |   Jurnal: $LOG_DIR/honeyai.log
EOF
