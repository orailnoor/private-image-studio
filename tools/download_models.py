#!/usr/bin/env python3
"""Download the Ideogram 4.6 model files into <root>/ComfyUI/models, resumable and SHA-256 verified.

    python download_models.py --root ~/private-image-studio            # Q4_K_M + INT8 encoder + VAE
    python download_models.py --quant Q5_K --with-lora                  # another quantisation, plus the Magic Prompt LoRA

The Hugging Face token is read from the HF_TOKEN environment variable, or from
~/.cache/huggingface/token. It is passed to curl on stdin, never on the command line.
Accept the licences first: https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy and
https://huggingface.co/Abiray/Ideogram-4.6-dev-GGUF   (Ideogram 4.6 Non-Commercial licence)
Requires curl (built into Windows 10+, macOS and most Linux).

Two options exist for the app, which runs this script for its "download the models" screen:
  --token-stdin   read the token from the first line of standard input (so it is not in the environment either)
  --json          print one JSON object per line (plan, progress, verify, file_done, done, error) instead of text
"""
import argparse, hashlib, json, os, shutil, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path

CHUNK = 256 * 1024 * 1024
COMFY = "ideogram-ai/Ideogram-4.6-dev-Comfy"
GGUF = "Abiray/Ideogram-4.6-dev-GGUF"
JSON = False


def emit(**kw):
    if JSON:
        print(json.dumps(kw), flush=True)


def log(*a):
    if not JSON:
        print(time.strftime("%H:%M:%S"), *a, flush=True)


def die(message):
    if JSON:
        emit(event="error", message=message)
        sys.exit(1)
    sys.exit(message)


def token(from_stdin):
    t = sys.stdin.readline().strip() if from_stdin else os.environ.get("HF_TOKEN", "").strip()
    f = Path.home() / ".cache" / "huggingface" / "token"
    if not t and not from_stdin and f.exists():
        t = f.read_text().strip()
    if not t:
        die("No Hugging Face token. Set HF_TOKEN or save it to ~/.cache/huggingface/token")
    return t


def meta(tok, repo, path):
    req = urllib.request.Request(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true", headers={"Authorization": f"Bearer {tok}"})
    try:
        tree = json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            die(f"Hugging Face refused the request for {repo}. Check that the token is a read token and that you "
                f"clicked Agree on the licence page of {repo}.")
        die(f"Hugging Face answered with an error (http {e.code}) for {repo}.")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        die(f"Could not reach huggingface.co ({getattr(e, 'reason', e)}). Check the internet connection.")
    for f in tree:
        if f["path"] == path:
            return f["lfs"]["size"], f["lfs"]["oid"]
    die(f"{path} was not found in {repo}")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 24), b""):
            h.update(b)
    return h.hexdigest()


def piece(tok, url, start, end, part, tick=None):
    """Fetch one byte range with curl. While it runs, tick(bytes_so_far) is called about once a second."""
    out = {}

    def run():
        out["r"] = subprocess.run(
            ["curl", "-sSL", "-K", "-", "-r", f"{start}-{end}", "-o", str(part), "-w", "%{http_code}",
             "--connect-timeout", "20", "--speed-time", "30", "--speed-limit", "20000", url],
            input=f'header = "Authorization: Bearer {tok}"\n', capture_output=True, text=True)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    while t.is_alive():
        t.join(1.0)
        if tick and part.exists():
            tick(part.stat().st_size)
    r = out["r"]
    return r.stdout.strip(), r.stderr.strip()


def drop(p):
    """Delete a file if possible. On Windows a .part file can stay locked for a moment by a curl that is still exiting."""
    for _ in range(10):
        try:
            if p.exists():
                p.unlink()
            return
        except PermissionError:
            time.sleep(1)


def fetch(tok, repo, path, dest, total, oid):
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = Path(str(dest) + ".part")
    drop(part)
    url = f"https://huggingface.co/{repo}/resolve/main/{path}"
    log("FILE", dest.name, f"{total / 1e9:.2f} GB")
    while True:
        have = dest.stat().st_size if dest.exists() else 0
        if have > total:
            dest.unlink(); continue
        if have == total:
            log("  verifying SHA-256 ...")
            emit(event="verify", name=dest.name)
            if sha256(dest) == oid:
                log("  OK", dest.name)
                emit(event="file_done", name=dest.name)
                return
            log("  checksum mismatch, starting over"); dest.unlink(); continue
        emit(event="progress", name=dest.name, done=have, total=total)
        code, err = piece(tok, url, have, min(have + CHUNK, total) - 1, part,
                          tick=lambda n, h=have: emit(event="progress", name=dest.name, done=min(h + n, total), total=total))
        got = part.stat().st_size if part.exists() else 0
        if code == "206" and got > 0:
            with open(dest, "ab") as o, open(part, "rb") as p:
                while True:
                    b = p.read(1 << 24)
                    if not b: break
                    o.write(b)
            log(f"  {(have + got) / 1e9:.2f} / {total / 1e9:.2f} GB")
        elif code in ("401", "403"):
            die("Hugging Face refused the download. Check the token and that you accepted the licence on both model pages.")
        else:
            log(f"  retry (http {code or '-'}) {err[:80]}"); time.sleep(5)
        drop(part)


def main():
    global JSON
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="~/private-image-studio")
    ap.add_argument("--quant", default="Q4_K_M", choices=["Q2_K", "Q3_K_M", "Q4_K_S", "Q4_K_M", "Q5_K", "Q6_K"])
    ap.add_argument("--with-lora", action="store_true", help="also download the experimental Magic Prompt LoRA (0.84 GB)")
    ap.add_argument("--no-lora", action="store_true", help="(the default) do not download the Magic Prompt LoRA")
    ap.add_argument("--token-stdin", action="store_true", help="read the token from the first line of standard input")
    ap.add_argument("--json", action="store_true", help="machine-readable progress, one JSON object per line")
    a = ap.parse_args()
    JSON = a.json
    m = Path(a.root).expanduser() / "ComfyUI" / "models"
    if not shutil.which("curl"):
        die("curl was not found. It is built into Windows 10 (version 1803) and newer, macOS and most Linux systems; "
            "install it, then run this again.")
    tok = token(a.token_stdin)
    jobs = [(GGUF, f"Ideogram-4.6-dev-{a.quant}.gguf", m / "unet" / f"Ideogram-4.6-dev-{a.quant}.gguf"),
            (COMFY, "text_encoders/qwen3vl_8b_int8_convrot.safetensors", m / "text_encoders" / "qwen3vl_8b_int8_convrot.safetensors"),
            (COMFY, "vae/flux2-vae.safetensors", m / "vae" / "flux2-vae.safetensors")]
    if a.with_lora and not a.no_lora:
        n = "qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors"
        jobs.append((COMFY, f"loras/{n}", m / "loras" / n))
    # look every file up first: a wrong token or an unaccepted licence shows up at once, before anything is written
    plan = [(repo, path, dest, *meta(tok, repo, path)) for repo, path, dest in jobs]
    emit(event="plan", files=[{"name": d.name, "total": t} for _, _, d, t, _ in plan])
    for repo, path, dest, total, oid in plan:
        fetch(tok, repo, path, dest, total, oid)
    log("ALL FILES VERIFIED")
    emit(event="done")


if __name__ == "__main__":
    main()
