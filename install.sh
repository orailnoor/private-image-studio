#!/bin/bash
# One-line installer for macOS and Linux:
#   curl -fsSL https://raw.githubusercontent.com/orailnoor/private-image-studio/main/install.sh | bash
# It downloads this project into ~/private-image-studio and runs ./setup.sh there. Safe to run again: if the folder
# already exists it updates it instead, then lets setup finish whatever is missing.
# You can read this file first; everything it does is shown below. Nothing is installed outside the project folder.
# Options (environment variables):
#   PIS_DIR=<folder>     where to install            (default: ~/private-image-studio)
#   PIS_REPO=<git url>   where to download from      (default: the GitHub project)
#   PIS_REF=<branch>     which branch or tag         (default: main)
#   PIS_NO_SETUP=1       only download, do not run setup.sh
# Extra arguments are handed to setup.sh, for example:   bash install.sh --skip-models
set -euo pipefail
DIR="${PIS_DIR:-$HOME/private-image-studio}"
REPO="${PIS_REPO:-https://github.com/orailnoor/private-image-studio.git}"
REF="${PIS_REF:-main}"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

command -v git  >/dev/null 2>&1 || die "git is required. On a Mac run:  xcode-select --install   (on Linux: install the git package), then run this again."
command -v curl >/dev/null 2>&1 || die "curl is required."

say "Private Image Studio: installing into $DIR"
if [ -d "$DIR/.git" ]; then
  echo "Found an existing install. Updating it (your images and model files are not touched)."
  git -C "$DIR" fetch --quiet origin "$REF" || die "Could not reach $REPO. Check the internet connection."
  git -C "$DIR" merge --ff-only --quiet FETCH_HEAD || die "The folder has local changes that stop an automatic update. Run 'git status' inside $DIR."
elif [ -e "$DIR" ] && [ -n "$(ls -A "$DIR" 2>/dev/null)" ]; then
  die "$DIR already exists and is not an empty install folder. Choose another place, for example:  PIS_DIR=\$HOME/studio bash install.sh"
else
  git clone --quiet --depth 1 --branch "$REF" "$REPO" "$DIR" || die "Could not download $REPO (branch $REF)."
fi

[ -x "$DIR/setup.sh" ] || chmod +x "$DIR/setup.sh" "$DIR/start.sh" "$DIR/Start Private Image Studio.command" 2>/dev/null || true
if [ "${PIS_NO_SETUP:-0}" = 1 ]; then
  say "Downloaded. Next:  cd \"$DIR\" && ./setup.sh"
  exit 0
fi
cd "$DIR"
./setup.sh "$@"
