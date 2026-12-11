#!/bin/bash
# Run Ideogram Studio at login on macOS (a per-user LaunchAgent; no sudo).
#   ./deploy/install_launchd.sh              install and start
#   ./deploy/install_launchd.sh --uninstall  stop and remove
# To require a password (needed if you listen on the network) put IDEOGRAM_TOKEN in your environment first:
#   IDEOGRAM_TOKEN='a long passphrase' ./deploy/install_launchd.sh
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="${IDEOGRAM_ROOT:-}"
if [ -z "$ROOT" ]; then if [ -x "$APP/venv/bin/python" ]; then ROOT="$APP"; else ROOT="$HOME/ideogram-app"; fi; fi
PLIST="$HOME/Library/LaunchAgents/com.ideogram.studio.plist"
if [ "${1:-}" = "--uninstall" ]; then
  launchctl bootout "gui/$(id -u)/com.ideogram.studio" 2>/dev/null || true
  rm -f "$PLIST"; echo "Removed."; exit 0
fi
[ -x "$ROOT/venv/bin/python" ] || { echo "No $ROOT/venv/bin/python. Set IDEOGRAM_ROOT to the folder that has ComfyUI and venv." >&2; exit 1; }
TOKEN_ENV=""
if [ -n "${IDEOGRAM_TOKEN:-}" ]; then
  TOKEN_ENV="    <key>IDEOGRAM_TOKEN</key><string>${IDEOGRAM_TOKEN//&/&amp;}</string>"$'\n'
  echo "The password will be stored in $PLIST (readable only by you)."
fi
mkdir -p "$(dirname "$PLIST")"
python3 - "$APP/deploy/com.ideogram.studio.plist.template" "$PLIST" "$ROOT" "$APP" "$TOKEN_ENV" <<'PY'
import sys
src, dst, root, app, tok = sys.argv[1:6]
s = open(src).read().replace("@ROOT@", root).replace("@APP@", app).replace("@TOKEN_ENV@", tok)
open(dst, "w").write(s)
PY
chmod 600 "$PLIST"
launchctl bootout "gui/$(id -u)/com.ideogram.studio" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Started. Open http://127.0.0.1:7860   (logs: $ROOT/studio.log)"
