#!/usr/bin/env python3
"""Download the Ideogram 4.6 model files into <root>/ComfyUI/models, resumable and SHA-256 verified.

    python download_models.py --root ~/private-image-studio            # Q4_K_M + INT8 encoder + VAE + Magic Prompt LoRA
    python download_models.py --quant Q5_K --no-lora

The Hugging Face token is read from the HF_TOKEN environment variable, or from
~/.cache/huggingface/token. It is passed to curl on stdin, never on the command line.
Accept the licences first: https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy and
https://huggingface.co/Abiray/Ideogram-4.6-dev-GGUF   (Ideogram 4.6 Non-Commercial licence)
Requires curl (built into Windows 10+, macOS and most Linux).
"""
import argparse, hashlib, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

CHUNK = 256 * 1024 * 1024
COMFY = "ideogram-ai/Ideogram-4.6-dev-Comfy"
GGUF = "Abiray/Ideogram-4.6-dev-GGUF"


def token():
    t = os.environ.get("HF_TOKEN", "").strip()
    f = Path.home() / ".cache" / "huggingface" / "token"
    if not t and f.exists():
        t = f.read_text().strip()
    if not t:
        sys.exit("No Hugging Face token. Set HF_TOKEN or save it to ~/.cache/huggingface/token")
    return t


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def meta(tok, repo, path):
    req = urllib.request.Request(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true", headers={"Authorization": f"Bearer {tok}"})
    for f in json.load(urllib.request.urlopen(req, timeout=30)):
        if f["path"] == path:
            return f["lfs"]["size"], f["lfs"]["oid"]
    sys.exit(f"{path} not found in {repo}")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def piece(tok, url, start, end, part):
    r = subprocess.run(["curl", "-sSL", "-K", "-", "-r", f"{start}-{end}", "-o", str(part), "-w", "%{http_code}",
                        "--connect-timeout", "20", "--speed-time", "30", "--speed-limit", "20000", url],
                       input=f'header = "Authorization: Bearer {tok}"\n', capture_output=True, text=True)
    return r.stdout.strip(), r.stderr.strip()


def fetch(tok, repo, path, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(dest) + ".part")
    total, oid = meta(tok, repo, path)
    url = f"https://huggingface.co/{repo}/resolve/main/{path}"
    log("FILE", dest.name, f"{total / 1e9:.2f} GB")
    while True:
        have = dest.stat().st_size if dest.exists() else 0
        if have > total:
            dest.unlink(); continue
        if have == total:
            log("  verifying SHA-256 ...")
            if sha256(dest) == oid:
                log("  OK", dest.name); return
            log("  checksum mismatch, starting over"); dest.unlink(); continue
        code, err = piece(tok, url, have, min(have + CHUNK, total) - 1, part)
        got = part.stat().st_size if part.exists() else 0
        if code == "206" and got > 0:
            with open(dest, "ab") as o, open(part, "rb") as p:
                while True:
                    b = p.read(1 << 24)
                    if not b: break
                    o.write(b)
            log(f"  {(have + got) / 1e9:.2f} / {total / 1e9:.2f} GB")
        else:
            log(f"  retry (http {code or '-'}) {err[:80]}"); time.sleep(5)
        if part.exists(): part.unlink()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="~/private-image-studio")
    ap.add_argument("--quant", default="Q4_K_M", choices=["Q2_K", "Q3_K_M", "Q4_K_S", "Q4_K_M", "Q5_K", "Q6_K"])
    ap.add_argument("--no-lora", action="store_true", help="skip the Magic Prompt LoRA (0.84 GB)")
    a = ap.parse_args()
    m = Path(a.root).expanduser() / "ComfyUI" / "models"
    tok = token()
    jobs = [(GGUF, f"Ideogram-4.6-dev-{a.quant}.gguf", m / "unet" / f"Ideogram-4.6-dev-{a.quant}.gguf"),
            (COMFY, "text_encoders/qwen3vl_8b_int8_convrot.safetensors", m / "text_encoders" / "qwen3vl_8b_int8_convrot.safetensors"),
            (COMFY, "vae/flux2-vae.safetensors", m / "vae" / "flux2-vae.safetensors")]
    if not a.no_lora:
        n = "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors"
        jobs.append((COMFY, f"loras/{n}", m / "loras" / n))
    for repo, path, dest in jobs:
        fetch(tok, repo, path, dest)
    log("ALL FILES VERIFIED")


if __name__ == "__main__":
    main()
