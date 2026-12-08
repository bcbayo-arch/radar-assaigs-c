#!/bin/bash
# Instal·la la tasca setmanal (dilluns 07:30) a launchd per a l'usuari actual.
# Desinstal·lar: scripts/macos/install-launchd.sh --desinstal-la
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd -P)"  # camí real, encara que s'hi arribi per un enllaç
LABEL="local.radar-assaigs.setmanal"
DEST="$HOME/Library/LaunchAgents/$LABEL.plist"
DOMAIN="gui/$(id -u)"

launchctl bootout "$DOMAIN/$LABEL" 2>/dev/null || true
if [[ "${1:-}" == "--desinstal-la" ]]; then
  rm -f "$DEST"
  echo "Desinstal·lat."
  exit 0
fi

[[ -x "$ROOT/.venv/bin/python" ]] || { echo "Falta l'entorn .venv (vegeu README)."; exit 1; }
case "$ROOT" in
  "$HOME/Documents"/*|"$HOME/Desktop"/*|"$HOME/Downloads"/*)
    echo "Atenció: $ROOT és dins d'una carpeta protegida de macOS."
    echo "launchd no hi podrà accedir (Operation not permitted). Moveu el projecte, p. ex. a ~/radar-assaigs-c."
    exit 1 ;;
esac
mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/state/logs"
chmod +x "$ROOT/scripts/macos/radar-setmanal.sh"
sed "s#__ROOT__#$ROOT#g" "$ROOT/scripts/macos/$LABEL.plist" > "$DEST"
plutil -lint "$DEST" >/dev/null
launchctl bootstrap "$DOMAIN" "$DEST"
echo "Instal·lat: $DEST"
echo "Per provar-lo ara:  launchctl kickstart -k $DOMAIN/$LABEL"
echo "Registre:           $ROOT/state/logs/setmanal-AAAA-MM-DD.log"
