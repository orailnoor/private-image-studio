#!/bin/bash
# Starts Private Image Studio from this folder (macOS and Linux). Runs the setup first if it has not been done yet.
# Extra arguments go to the app, e.g.  ./start.sh --port 8000
cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"
if [ ! -f .setup-complete ] || ! "$HERE/venv/bin/python" -c "import aiohttp, torch" 2>/dev/null; then
  echo "Setting up Private Image Studio inside $HERE (first run only; this takes a while)..."
  if ! ./setup.sh; then
    echo; echo "Setup did not finish. Fix the problem shown above, then start this again: it continues where it stopped."
    read -rp "Press Enter to close. " _ || true
    exit 1
  fi
fi
exec "$HERE/venv/bin/python" -m image_studio --root "$HERE" "$@"
