#!/bin/bash
# Update Private Image Studio to the latest version (macOS and Linux).
#   ./update.sh
# It downloads the newest code, moves ComfyUI to the version that code was tested with, and refreshes the Python
# packages if they changed. Your images and your model files are not touched. Close the app first.
set -euo pipefail
cd "$(dirname "$0")"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
[ -f image_studio/__main__.py ] || die "Run this from the Private Image Studio folder."
[ -d .git ] || die "This copy was not installed with git, so it cannot update itself. Run install.sh again into a new folder (your model files can be moved over: ComfyUI/models)."
command -v git >/dev/null 2>&1 || die "git is required."
if curl -s -m 2 -o /dev/null "http://127.0.0.1:${IMAGE_STUDIO_PORT:-7860}/healthz" 2>/dev/null; then
  die "Private Image Studio seems to be running. Close it (Ctrl+C in its window), then run ./update.sh again."
fi

say "Checking for a new version"
before="$(git rev-parse HEAD)"
git pull --ff-only --quiet || die "Could not update automatically: either there is no internet connection or this folder has local changes ('git status' shows them)."
after="$(git rev-parse HEAD)"
if [ "$before" = "$after" ]; then
  echo "The code is already the latest version."
else
  echo "Updated. What is new:"
  git --no-pager log --format='  - %s' "$before..$after" | head -15
fi

./setup.sh --skip-models
say "Update finished. Start the app again with ./start.sh"
