#!/bin/bash
# Remove what setup installed inside this folder (macOS and Linux), after showing what and asking.
#   ./uninstall.sh                 remove Python, ComfyUI and the model files, and the start-at-login item if you added one
#   ./uninstall.sh --keep-models   keep ComfyUI/models (so a later setup does not download 16 GB again)
#   ./uninstall.sh --images        also delete the images you made (default folder: ~/Pictures/PrivateImageStudio)
#   ./uninstall.sh --yes           do not ask
# Your images are kept unless you ask for --images. The project code itself stays: delete this folder when you are done.
set -euo pipefail
cd "$(dirname "$0")"
HERE="$(pwd)"
say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
[ -f image_studio/__main__.py ] || die "Run this from the Private Image Studio folder."
KEEP=0; IMAGES=0; YES=0
for a in "$@"; do case "$a" in --keep-models) KEEP=1;; --images) IMAGES=1;; --yes|-y) YES=1;; -h|--help) sed -n 2,8p "$0" | cut -c3-; exit 0;; *) die "Unknown option: $a";; esac; done
if curl -s -m 2 -o /dev/null "http://127.0.0.1:${IMAGE_STUDIO_PORT:-7860}/healthz" 2>/dev/null; then
  die "Private Image Studio seems to be running. Close it first, then run this again."
fi

size() { du -sh "$1" 2>/dev/null | cut -f1; }
PLIST="$HOME/Library/LaunchAgents/com.privateimagestudio.app.plist"
UNIT="$HOME/.config/systemd/user/private-image-studio.service"
OUT="${IMAGE_STUDIO_OUTPUT:-$HOME/Pictures/PrivateImageStudio}"; OUT="${OUT/#\~/$HOME}"
say "This will remove, inside $HERE:"
ITEMS=()
for d in venv .tools; do [ -e "$d" ] && { printf '  %-22s %s\n' "$d" "$(size "$d")"; ITEMS+=("$d"); }; done
for f in .setup-complete .cpu-mode; do [ -e "$f" ] && ITEMS+=("$f"); done
if [ -d ComfyUI ]; then
  if [ "$KEEP" = 1 ]; then printf '  %-22s %s (without ComfyUI/models)\n' "ComfyUI" "$(size ComfyUI)"; else printf '  %-22s %s (includes the model files)\n' "ComfyUI" "$(size ComfyUI)"; fi
fi
[ -f "$PLIST" ] && { echo "  start-at-login item (macOS)"; }
[ -f "$UNIT" ] && { echo "  start-at-login service (Linux)"; }
if [ "$IMAGES" = 1 ]; then
  if [ -d "$OUT" ] && [ "$OUT" != "$HOME" ] && [ "$OUT" != "/" ]; then printf '  %-22s %s  <- your images\n' "$OUT" "$(size "$OUT")"; else IMAGES=0; echo "  (no images folder found at $OUT)"; fi
else
  [ -d "$OUT" ] && echo "  Your images in $OUT are kept."
fi
[ ${#ITEMS[@]} -eq 0 ] && [ ! -d ComfyUI ] && [ ! -f "$PLIST" ] && [ "$IMAGES" = 0 ] && { echo "  Nothing to remove."; exit 0; }
if [ "$YES" != 1 ]; then
  printf '\nType yes to continue: '; read -r ans || ans=""
  [ "$ans" = yes ] || { echo "Cancelled. Nothing was removed."; exit 0; }
fi

[ -f "$PLIST" ] && { launchctl bootout "gui/$(id -u)/com.privateimagestudio.app" 2>/dev/null || true; rm -f "$PLIST"; }
[ -f "$UNIT" ] && { systemctl --user disable --now private-image-studio.service 2>/dev/null || true; rm -f "$UNIT"; }
for i in "${ITEMS[@]+"${ITEMS[@]}"}"; do rm -rf -- "./$i"; done
if [ -d ComfyUI ]; then
  if [ "$KEEP" = 1 ]; then find ComfyUI -mindepth 1 -maxdepth 1 ! -name models -exec rm -rf {} +; else rm -rf -- ./ComfyUI; fi
fi
[ "$IMAGES" = 1 ] && rm -rf -- "$OUT"
rm -f studio.log comfyui.log install.log 2>/dev/null || true
say "Removed."
echo "The project folder itself is still here ($HERE). To finish, delete it:  rm -rf \"$HERE\""
