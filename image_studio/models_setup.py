"""Download the model files from inside the app (the same resumable, checksum-verified downloader the setup script uses).

The Hugging Face token goes to the downloader on its standard input only: never on a command line, never in its
environment, never in a log, never back to the browser, and it is not kept after the download ends.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import sys
import time
from pathlib import Path

log = logging.getLogger("studio.setup")

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "download_models.py"
TOKEN_RE = re.compile(r"hf_[A-Za-z0-9_\-]{16,200}")
EXPECTED_BYTES = 15_900_000_000          # the three files together (about 15.9 GB)
SLACK_BYTES = 1_000_000_000


class SetupError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class Downloader:
    def __init__(self, cfg, on_finished=None, cmd=None):
        self.cfg, self.on_finished = cfg, on_finished
        self.cmd = cmd                      # tests replace the command; None means the real downloader
        self.state, self.message = "idle", ""
        self.files: list[dict] = []
        self.started = 0.0
        self.proc = None
        self.task = None
        self._cancelled = False
        self._error = False

    # ------------------------------------------------------------------ view
    def public(self):
        done = sum(min(f["done"], f["total"]) for f in self.files)
        total = sum(f["total"] for f in self.files)
        return {"state": self.state, "message": self.message, "files": [dict(f) for f in self.files],
                "done": done, "total": total, "elapsed": int(time.time() - self.started) if self.started else 0,
                "needGb": round((EXPECTED_BYTES + SLACK_BYTES) / 1e9)}

    @property
    def running(self):
        return self.state == "running"

    # ----------------------------------------------------------------- start
    def _argv(self):
        if self.cmd:
            return list(self.cmd)
        if not SCRIPT.is_file():
            raise SetupError("The downloader script (tools/download_models.py) is missing from this install. "
                             "Run setup.sh (or setup.bat) from the project folder instead.", 500)
        return [sys.executable, str(SCRIPT), "--root", str(self.cfg.root), "--json", "--token-stdin", "--no-lora"]

    def _free_bytes_needed(self):
        have = 0
        models = self.cfg.root / "ComfyUI" / "models"
        if models.is_dir():
            for p in models.rglob("*"):
                try:
                    if p.is_file() and p.suffix in (".gguf", ".safetensors", ".part"):
                        have += p.stat().st_size
                except OSError:
                    pass
        return max(0, EXPECTED_BYTES - have) + SLACK_BYTES

    async def start(self, token, accepted):
        if self.running:
            raise SetupError("A download is already running.", 409)
        if accepted is not True:
            raise SetupError("Please confirm that you accepted the Ideogram 4.6 licence on both model pages.")
        token = (token or "").strip() if isinstance(token, str) else ""
        if not TOKEN_RE.fullmatch(token):
            raise SetupError("That does not look like a Hugging Face token. It starts with hf_ and has no spaces. "
                             "Create a read token at huggingface.co/settings/tokens.")
        argv = self._argv()
        root = self.cfg.root
        if not (root / "ComfyUI").is_dir():
            raise SetupError("ComfyUI is not installed in " + str(root) + ". Run setup.sh (or setup.bat) first.", 409)
        try:
            free = shutil.disk_usage(root).free
        except OSError:
            free = None
        need = self._free_bytes_needed()
        if free is not None and free < need:
            raise SetupError(f"Not enough free disk space: about {need / 1e9:.0f} GB are needed and "
                             f"{free / 1e9:.0f} GB are free.", 507)
        self.state, self.message, self.files, self.started, self._cancelled = "running", "Starting…", [], time.time(), False
        env = {k: v for k, v in os.environ.items() if k not in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN")}
        env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")   # the progress lines are read as UTF-8 on every platform
        try:
            self.proc = await asyncio.create_subprocess_exec(
                *argv, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, env=env, cwd=str(root))
        except OSError as e:
            self.state, self.message = "error", f"Could not start the downloader: {e.strerror or e}"
            raise SetupError(self.message, 500)
        self.task = asyncio.create_task(self._run(token))
        log.info("model download started")

    async def cancel(self):
        if not self.running:
            return False
        self._cancelled = True
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.terminate()
            except ProcessLookupError:
                pass
        return True

    async def close(self):
        await self.cancel()
        if self.task:
            try:
                await asyncio.wait_for(asyncio.shield(self.task), 5)
            except Exception:
                pass

    # ------------------------------------------------------------------- run
    def _scrub(self, text, token):
        if token:
            text = text.replace(token, "***")
        return TOKEN_RE.sub("***", text)

    def _apply(self, ev):
        kind = ev.get("event")
        if kind == "plan":
            self.files = [{"name": str(f["name"]), "total": int(f["total"]), "done": 0, "state": "waiting"} for f in ev.get("files", [])]
            self.message = "Downloading…"
        elif kind in ("progress", "verify", "file_done"):
            for f in self.files:
                if f["name"] == ev.get("name"):
                    if kind == "progress":
                        f["done"], f["state"] = max(0, int(ev.get("done", 0))), "downloading"
                    elif kind == "verify":
                        f["done"], f["state"] = f["total"], "verifying"
                        self.message = "Checking " + f["name"] + "…"
                    else:
                        f["done"], f["state"] = f["total"], "done"
        elif kind == "error":
            self.message = str(ev.get("message", "The download failed."))[:600]
            self._error = True

    async def _run(self, token):
        proc, self._error, errtail = self.proc, False, []

        async def feed():
            try:
                proc.stdin.write((token + "\n").encode())
                await proc.stdin.drain()
                proc.stdin.close()
            except (BrokenPipeError, ConnectionResetError):
                pass

        async def read_err():
            while True:
                line = await proc.stderr.readline()
                if not line:
                    return
                errtail.append(line.decode("utf-8", "replace"))
                del errtail[:-8]

        try:
            await feed()
            err_task = asyncio.create_task(read_err())
            finished = False
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                try:
                    ev = json.loads(raw)
                except ValueError:
                    continue                      # not one of ours
                if isinstance(ev, dict):
                    self._apply(ev)
                    finished = finished or ev.get("event") == "done"
            code = await proc.wait()
            await err_task
            if self._cancelled:
                self.state, self.message = "cancelled", "Cancelled. Press Download to continue where it stopped."
            elif code == 0 and finished:
                self.state, self.message = "done", "All model files are downloaded and verified."
            else:
                if not self._error:
                    tail = self._scrub("".join(errtail).strip().splitlines()[-1] if errtail else "", token)
                    self.message = tail or "The download stopped unexpectedly."
                self.state = "error"
        except asyncio.CancelledError:
            if proc.returncode is None:
                proc.kill()
            raise
        except Exception as e:                      # never let a bug leave the screen stuck on "running"
            log.exception("download failed")
            self.state, self.message = "error", "The download failed: " + self._scrub(str(e), token)
        finally:
            if proc.returncode is None:
                proc.kill()
        self.message = self._scrub(self.message, token)
        token = None                                # not kept
        log.info("model download %s", self.state)
        if self.state == "done" and self.on_finished:
            try:
                await self.on_finished()
            except Exception:
                log.exception("after-download check failed")
