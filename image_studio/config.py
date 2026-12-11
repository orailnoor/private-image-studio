"""Command-line and environment configuration."""
import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

LOOPBACK = ("127.0.0.1", "localhost", "::1")


@dataclass
class Config:
    root: Path
    host: str = "127.0.0.1"
    port: int = 7860
    comfy_port: int = 8188
    output: Path = Path.home() / "Pictures" / "PrivateImageStudio"
    no_backend: bool = False
    no_browser: bool = False
    token: str = ""
    allow_hosts: tuple = ()
    max_queue: int = 5
    max_upload_mb: int = 25
    keep_days: int = 0          # 0 = keep generated images forever
    magic_tokens: int = 2048
    log_file: str = ""
    insecure: bool = False
    cpu: bool = False           # run ComfyUI on the CPU (no usable GPU)
    # internal tuning (not exposed on the command line; tests shorten these)
    poll_interval: float = 1.0
    watchdog_interval: float = 10.0
    stop_grace: float = 15.0     # seconds ComfyUI gets to honour a stop request before it is killed
    job_timeout: int = 1800

    @property
    def use_cpu(self) -> bool:
        """CPU mode: asked for, or the setup script found no usable GPU and left a .cpu-mode marker."""
        return self.cpu or (self.root / ".cpu-mode").exists()

    @property
    def loopback(self) -> bool:
        return self.host in LOOPBACK


def default_root() -> str:
    """The folder that holds this app, if ComfyUI was installed next to it (the self-contained layout)."""
    here = Path(__file__).resolve().parent.parent
    return str(here) if (here / "ComfyUI").is_dir() else "~/private-image-studio"


def _env(name, default=""):
    return os.environ.get(f"IMAGE_STUDIO_{name}", default)


def parse(argv=None) -> Config:
    ap = argparse.ArgumentParser(prog="private-image-studio", description="Private Image Studio (web)")
    ap.add_argument("--root", default=_env("ROOT", default_root()), help="folder containing ComfyUI/ and venv/")
    ap.add_argument("--host", default=_env("HOST", "127.0.0.1"), help="interface to listen on; anything other than loopback requires --token")
    ap.add_argument("--port", type=int, default=int(_env("PORT", "7860")))
    ap.add_argument("--comfy-port", type=int, default=int(_env("COMFY_PORT", "8188")))
    ap.add_argument("--output", default=_env("OUTPUT", "~/Pictures/PrivateImageStudio"), help="where images are saved")
    ap.add_argument("--no-backend", action="store_true", help="do not start ComfyUI, expect it to be running")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--token", default=_env("TOKEN"), help="access password (or set IMAGE_STUDIO_TOKEN). Required when not listening on loopback")
    ap.add_argument("--allow-host", action="append", default=[], help="extra Host header name to accept (repeatable)")
    ap.add_argument("--max-queue", type=int, default=int(_env("MAX_QUEUE", "5")), help="jobs waiting or running at once")
    ap.add_argument("--max-upload-mb", type=int, default=int(_env("MAX_UPLOAD_MB", "25")))
    ap.add_argument("--keep-days", type=int, default=int(_env("KEEP_DAYS", "0")), help="delete generated images older than N days (0 = never)")
    ap.add_argument("--magic-tokens", type=int, default=int(_env("MAGIC_TOKENS", "2048")), help="max tokens for Magic Prompt")
    ap.add_argument("--log-file", default=_env("LOG_FILE"), help="write a rotating log here")
    ap.add_argument("--cpu", action="store_true", default=_env("CPU") in ("1", "true", "yes"), help="run ComfyUI on the CPU (slow; for machines without a usable GPU)")
    ap.add_argument("--stop-grace", type=float, default=float(_env("STOP_GRACE", "15")), help="seconds ComfyUI gets to honour Stop before it is killed and restarted (default 15)")
    ap.add_argument("--insecure-no-auth", action="store_true", help="allow a non-loopback host without a token (unsafe)")
    a = ap.parse_args(argv)
    cfg = Config(root=Path(a.root).expanduser(), host=a.host, port=a.port, comfy_port=a.comfy_port,
                 output=Path(a.output).expanduser(), no_backend=a.no_backend, no_browser=a.no_browser,
                 token=a.token, allow_hosts=tuple(h.lower() for h in a.allow_host), max_queue=max(1, a.max_queue),
                 max_upload_mb=max(1, a.max_upload_mb), keep_days=max(0, a.keep_days),
                 magic_tokens=max(16, a.magic_tokens), log_file=a.log_file, insecure=a.insecure_no_auth, cpu=a.cpu, stop_grace=max(0.5, a.stop_grace))
    if not cfg.loopback and not cfg.token and not cfg.insecure:
        sys.exit("Refusing to listen on %s without a password. Pass --token (or IMAGE_STUDIO_TOKEN), "
                 "or --insecure-no-auth if you really want an open server." % cfg.host)
    return cfg
