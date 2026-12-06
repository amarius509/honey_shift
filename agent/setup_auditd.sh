#!/usr/bin/env bash
# HoneyShare - configurare auditd (M1, Kali Linux / Debian). Rulează O SINGURĂ DATĂ, cu sudo:
#   cd ~/honeyshare && sudo bash agent/setup_auditd.sh            (folder implicit: data/honeyfiles)
#   sudo bash agent/setup_auditd.sh /cale/catre/honeyfiles         (alt folder, FĂRĂ spații în cale)
# Ce face: instalează auditd, pornește serviciul și adaugă regula care înregistrează orice
# citire/scriere/schimbare de atribute în folderul cu documente-capcană (cheia "honeyshare").
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "EROARE: rulează cu sudo:  sudo bash $0" >&2
  exit 1
fi

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HONEY_DIR="${1:-${HONEY_DIR:-$HERE/../data/honeyfiles}}"

if [ ! -d "$HONEY_DIR" ]; then
  echo "EROARE: folderul $HONEY_DIR nu există." >&2
  echo "Pornește mai întâi agentul o dată (python -m agent.main --local) ca să creeze documentele, apoi reia scriptul." >&2
  exit 1
fi
HONEY_DIR="$(realpath "$HONEY_DIR")"
case "$HONEY_DIR" in *" "*) echo "EROARE: calea nu trebuie să conțină spații: $HONEY_DIR" >&2; exit 1;; esac

if ! command -v auditctl >/dev/null 2>&1; then
  echo ">> Instalez auditd (apt)..."
  apt-get update -y
  apt-get install -y auditd
fi

echo ">> Pornesc serviciul auditd..."
systemctl enable --now auditd

RULE_FILE=/etc/audit/rules.d/honeyshare.rules
echo "-w $HONEY_DIR -p rwa -k honeyshare" > "$RULE_FILE"
echo ">> Regulă scrisă în $RULE_FILE:"
cat "$RULE_FILE"

echo ">> Încarc regulile..."
if ! augenrules --load; then
  echo "augenrules a eșuat; încerc direct cu auditctl (regula nu rămâne după restart)"
  auditctl -w "$HONEY_DIR" -p rwa -k honeyshare
fi

echo ">> Reguli active cu cheia honeyshare:"
auditctl -l | grep honeyshare || { echo "ATENȚIE: regula nu apare în auditctl -l (regulile pot fi blocate cu '-e 2' până la restart)" >&2; exit 1; }

echo
echo "GATA. Test rapid (în alt terminal):"
echo "  cat \"$HONEY_DIR\"/Passwords_Backup.txt >/dev/null && sudo ausearch -k honeyshare -i | tail -n 12"
