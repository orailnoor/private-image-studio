#!/bin/bash
# Run Private Image Studio at login on macOS (a per-user LaunchAgent; no sudo).
#   ./deploy/install_launchd.sh              install and start
#   ./deploy/install_launchd.sh --uninstall  stop and remove
# To require a password (needed if you listen on the network) put IMAGE_STUDIO_TOKEN in your environment first:
#   IMAGE_STUDIO_TOKEN='a long passphrase' ./deploy/install_launchd.sh
set -euo pipefail
APP="$(cd "$(dirname "$0")/.." && pwd)"
ROOT="${IMAGE_STUDIO_ROOT:-}"
if [ -z "$ROOT" ]; then if [ -x "$APP/venv/bin/python" ]; then ROOT="$APP"; else ROOT="$HOME/private-image-studio"; fi; fi
PLIST="$HOME/Library/LaunchAgents/com.privateimagestudio.app.plist"
if [ "${1:-}" = "--uninstall" ]; then
  launchctl bootout "gui/$(id -u)/com.privateimagestudio.app" 2>/dev/null || true
  rm -f "$PLIST"; echo "Removed."; exit 0
fi
[ -x "$ROOT/venv/bin/python" ] || { echo "No $ROOT/venv/bin/python. Set IMAGE_STUDIO_ROOT to the folder that has ComfyUI and venv." >&2; exit 1; }
TOKEN_ENV=""
if [ -n "${IMAGE_STUDIO_TOKEN:-}" ]; then
  TOKEN_ENV="    <key>IMAGE_STUDIO_TOKEN</key><string>${IMAGE_STUDIO_TOKEN//&/&amp;}</string>"$'\n'
  echo "The password will be stored in $PLIST (readable only by you)."
fi
mkdir -p "$(dirname "$PLIST")"
python3 - "$APP/deploy/com.privateimagestudio.app.plist.template" "$PLIST" "$ROOT" "$APP" "$TOKEN_ENV" <<'PY'
import sys
src, dst, root, app, tok = sys.argv[1:6]
s = open(src).read().replace("@ROOT@", root).replace("@APP@", app).replace("@TOKEN_ENV@", tok)
open(dst, "w").write(s)
PY
chmod 600 "$PLIST"
launchctl bootout "gui/$(id -u)/com.privateimagestudio.app" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Started. Open http://127.0.0.1:7860   (logs: $ROOT/studio.log)"
