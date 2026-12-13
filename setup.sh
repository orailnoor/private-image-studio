#!/bin/bash
# First-run setup for macOS and Linux. Installs everything INSIDE this folder:
#   .tools/  (the uv installer, its Python 3.12 and a temporary download cache)
#   venv/    ComfyUI/    ComfyUI/models/   (the backend and the Ideogram model files)
# Safe to run again: it only does what is still missing, and resumes interrupted model downloads.
#   ./setup.sh                  everything
#   ./setup.sh --skip-models    backend only (add the model files yourself, or run this again later)
#   ./setup.sh --with-lora      also download the experimental Magic Prompt LoRA (0.84 GB)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; cd "$HERE"
SKIP_MODELS=0; LORA="--no-lora"
for a in "$@"; do case "$a" in --skip-models) SKIP_MODELS=1;; --with-lora) LORA="--with-lora";; esac; done

# The exact versions this was tested with
COMFY_URL="https://github.com/comfyanonymous/ComfyUI.git";        COMFY_SHA="c21722a1c0b596629d055ac5f55490f42859ecdb"
GGUF_URL="https://github.com/molbal/ComfyUI-GGUF.git";            GGUF_SHA="81f36548bbe866dbf30053ff8fac6f8a49ccaa2c"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
die() { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }
command -v git  >/dev/null || die "git is required. On a Mac run:  xcode-select --install   then try again."
command -v curl >/dev/null || die "curl is required."
OS="$(uname -s)"; ARCH="$(uname -m)"
[ "$OS" = Darwin ] && [ "$ARCH" != arm64 ] && say "Note: this was tested on Apple Silicon only; an Intel Mac will be very slow."

# Keep every download inside this folder, so deleting the folder removes everything.
mkdir -p .tools
export UV_PYTHON_INSTALL_DIR="$HERE/.tools/python" UV_CACHE_DIR="$HERE/.tools/cache"

say "1/5  Python tools"
if command -v uv >/dev/null 2>&1; then UV="$(command -v uv)"
elif [ -x .tools/uv ]; then UV="$HERE/.tools/uv"
else
  echo "Downloading the uv installer from astral.sh (about 15 MB)..."
  curl -fsSL https://astral.sh/uv/install.sh -o .tools/uv-install.sh
  UV_UNMANAGED_INSTALL="$HERE/.tools" UV_NO_MODIFY_PATH=1 sh .tools/uv-install.sh >/dev/null
  UV="$HERE/.tools/uv"
fi
[ -x "$UV" ] || die "Could not install uv."

say "2/5  ComfyUI and the GGUF node (pinned, tested versions)"
MOVED=0
fetch() {   # url sha dest   (a re-run, for example from update.sh, moves an existing copy to the pinned commit)
  if [ -d "$3/.git" ]; then
    if [ "$(git -C "$3" rev-parse HEAD 2>/dev/null)" = "$2" ]; then echo "  $3 already there"; return; fi
    echo "  updating $3 to the tested version"
    git -C "$3" fetch -q --depth 1 "$1" "$2" && git -C "$3" checkout -q -f FETCH_HEAD && MOVED=1 || die "Could not update $3. Check the internet connection."
    return
  fi
  mkdir -p "$3"; git -C "$3" init -q; git -C "$3" fetch -q --depth 1 "$1" "$2"; git -C "$3" checkout -q FETCH_HEAD
}
fetch "$COMFY_URL" "$COMFY_SHA" ComfyUI
fetch "$GGUF_URL" "$GGUF_SHA" ComfyUI/custom_nodes/ComfyUI-GGUF

say "3/5  Python 3.12 environment"
PY="$HERE/venv/bin/python"
if [ -x "$PY" ] && "$PY" -c "import aiohttp, torch, gguf" 2>/dev/null; then
  if [ "$MOVED" = 1 ]; then echo "  refreshing ComfyUI's requirements"; "$UV" pip install --python "$PY" -r ComfyUI/requirements.txt "gguf>=0.19" aiohttp pillow; else echo "  already installed"; fi
else
  rm -rf venv
  "$UV" venv --python 3.12 venv
  EXTRA=""
  if [ "$OS" = Darwin ]; then TORCH="torch==2.15.0 torchvision==0.29.2 torchaudio==2.11.1"
  elif command -v nvidia-smi >/dev/null 2>&1; then TORCH="torch torchvision torchaudio"; rm -f .cpu-mode
  else TORCH="torch torchvision torchaudio"; EXTRA="--index-url https://download.pytorch.org/whl/cpu"
       echo "  No NVIDIA GPU found: installing the CPU build (slow, many minutes per image)"; echo cpu > .cpu-mode; fi
  "$UV" pip install --python "$PY" $TORCH $EXTRA
  "$UV" pip install --python "$PY" -r ComfyUI/requirements.txt "gguf>=0.19" aiohttp pillow
fi
rm -rf .tools/cache

say "4/5  Model files"
M=ComfyUI/models
mkdir -p $M/unet $M/text_encoders $M/vae $M/loras
have_models() { [ -s $M/unet/Ideogram-4.6-dev-Q4_K_M.gguf ] && [ -s $M/text_encoders/qwen3vl_8b_int8_convrot.safetensors ] && [ -s $M/vae/flux2-vae.safetensors ]; }
if have_models; then echo "  already downloaded"
elif [ "$SKIP_MODELS" = 1 ]; then echo "  skipped (put the files in $M/unet, text_encoders and vae, or run ./setup.sh later)"
else
  if [ -z "${HF_TOKEN:-}" ] && [ ! -s "$HOME/.cache/huggingface/token" ]; then
    cat <<'TXT'
  The model files (about 16 GB) are gated on Hugging Face. Before continuing:
    1. Sign in at https://huggingface.co and accept the licence on BOTH pages:
         https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy
         https://huggingface.co/Abiray/Ideogram-4.6-dev-GGUF
       (Ideogram 4.6 Non-Commercial licence: free under US$1M annual revenue, no hosted/API service.)
    2. Create a READ token at https://huggingface.co/settings/tokens
  The token is used for this run only and is not saved. Press Enter without a token to skip for now.
TXT
    read -rsp "  Hugging Face token: " HF_TOKEN || true; echo
    export HF_TOKEN
  fi
  if [ -n "${HF_TOKEN:-}" ] || [ -s "$HOME/.cache/huggingface/token" ]; then
    "$PY" tools/download_models.py --root "$HERE" $LORA
  else
    echo "  skipped. Run ./setup.sh again when you have a token."
  fi
fi

say "5/5  Done"
date > .setup-complete
echo
echo "Setup finished. Start the app with:  ./start.sh   (on a Mac you can also double-click 'Start Private Image Studio.command')"
if ! have_models; then echo "Note: the model files are not all there yet, so the app will show a setup screen. Run ./setup.sh again when you have your Hugging Face token."; fi
