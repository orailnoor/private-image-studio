"""ComfyUI client plus supervision of the ComfyUI process we start."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import platform
import subprocess
import sys
import time
import uuid
from pathlib import Path

import aiohttp

log = logging.getLogger("studio.backend")


class BackendError(RuntimeError):
    pass


class Backend:
    def __init__(self, cfg, session):
        self.cfg, self.session = cfg, session
        self.base = f"http://127.0.0.1:{cfg.comfy_port}"
        self.client_id = uuid.uuid4().hex
        self.proc = None
        self.log_fh = None
        self.owned = False          # True only for a ComfyUI process this program started
        self.state, self.message = "starting", "Starting ComfyUI…"
        self.epoch = 0              # bumps whenever ComfyUI (re)starts, so running jobs know their prompt is gone
        self.models = {"unet": [], "clip": [], "vae": []}
        self.loras, self.sched, self.warnings = [], {}, []
        self.device, self.blocking = {"type": "", "name": ""}, False   # what ComfyUI computes on; True when nothing can be generated yet
        self.restarts = []
        self._lora_checked = 0.0
        self._boot = asyncio.Lock()

    # ------------------------------------------------------------ status
    def set(self, state, message):
        if state != self.state:
            log.info("backend %s: %s", state, message)
        self.state, self.message = state, message

    @property
    def ready(self):
        return self.state == "ready"

    def comfy_dir(self) -> Path:
        return self.cfg.root / "ComfyUI"

    def python_exe(self) -> str:
        sub = "Scripts/python.exe" if platform.system() == "Windows" else "bin/python"
        cand = self.cfg.root / "venv" / sub
        return str(cand) if cand.exists() else sys.executable

    # ------------------------------------------------------------ process
    def spawn(self):
        main = self.comfy_dir() / "main.py"
        if not main.exists():
            return f"ComfyUI not found at {main}. Use --root to point at the folder that contains ComfyUI/."
        logfile = self.cfg.root / "comfyui.log"
        try:
            if logfile.exists() and logfile.stat().st_size > 10 * 1024 * 1024:
                os.replace(logfile, logfile.with_name("comfyui.log.1"))
        except OSError:
            pass                    # on Windows the old log can still be locked by a ComfyUI that is shutting down
        try:
            if self.log_fh:
                self.log_fh.close()
            self.log_fh = open(logfile, "ab")
            env = dict(os.environ, PYTORCH_ENABLE_MPS_FALLBACK="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
            args = [self.python_exe(), "main.py", "--listen", "127.0.0.1", "--port", str(self.cfg.comfy_port)]
            if self.cfg.use_cpu:
                args.append("--cpu")
            self.proc = subprocess.Popen(
                args,
                cwd=str(main.parent), env=env, stdout=self.log_fh, stderr=subprocess.STDOUT)
        except OSError as e:
            return f"Could not start ComfyUI: {e}"
        return None

    async def stop_proc(self):
        p, self.proc = self.proc, None
        self.owned = False
        if p and p.poll() is None:
            p.terminate()
            try:
                await asyncio.wait_for(asyncio.to_thread(p.wait), 10)
            except asyncio.TimeoutError:
                p.kill()
                await asyncio.to_thread(p.wait)
        if self.log_fh:
            self.log_fh.close()
            self.log_fh = None

    async def ping(self) -> bool:
        try:
            async with self.session.get(f"{self.base}/system_stats", timeout=aiohttp.ClientTimeout(total=3)) as r:
                return r.status == 200
        except Exception:
            return False

    async def start(self):
        async with self._boot:
            self.set("starting", "Starting ComfyUI…")
            if not await self.ping():
                if self.cfg.no_backend:
                    return self.set("failed", f"ComfyUI is not running at {self.base}")
                err = self.spawn()
                if err:
                    return self.set("failed", err)
                self.owned = True
            else:
                self.owned = self.proc is not None and self.proc.poll() is None
            for _ in range(300):
                if await self.ping():
                    break
                if self.proc and self.proc.poll() is not None:
                    return self.set("failed", f"ComfyUI exited while starting. See {self.cfg.root / 'comfyui.log'}")
                await asyncio.sleep(1)
            else:
                return self.set("failed", "ComfyUI did not start within 5 minutes")
            try:
                await self.discover()
            except Exception as e:
                return self.set("failed", f"Could not read ComfyUI's model list: {e}")
            self.epoch += 1
            self.set("ready", "Backend ready")

    async def watchdog(self):
        fails = 0
        while True:
            await asyncio.sleep(self.cfg.watchdog_interval)
            if self.state in ("starting", "restarting"):
                continue
            if await self.ping():
                fails = 0
                if self.state != "ready":          # an external ComfyUI came back
                    try:
                        await self.discover()
                        self.epoch += 1
                        self.set("ready", "Backend ready")
                    except Exception:
                        pass
                continue
            fails += 1
            dead = self.proc is not None and self.proc.poll() is not None
            if fails < (1 if dead else 3 if not self.owned else 6):
                continue
            if self.owned or dead:
                if self._may_restart():
                    self.set("restarting", "ComfyUI stopped; restarting it…")
                    await self.stop_proc()
                    asyncio.create_task(self.start())
                else:
                    self.set("failed", f"ComfyUI keeps crashing. See {self.cfg.root / 'comfyui.log'}")
            else:
                self.set("failed", f"Lost the connection to ComfyUI at {self.base}")
            fails = 0

    def _may_restart(self) -> bool:
        now = time.time()
        self.restarts = [t for t in self.restarts if now - t < 600]
        if len(self.restarts) >= 5:
            return False
        self.restarts.append(now)
        return True

    # ------------------------------------------------------------ discovery
    async def required(self, node):
        try:
            async with self.session.get(f"{self.base}/object_info/{node}", timeout=aiohttp.ClientTimeout(total=15)) as r:
                d = await r.json()
            return d[node]["input"].get("required", {})
        except Exception:
            return {}

    async def options(self, node, key):
        field = (await self.required(node)).get(key)
        return list(field[0]) if field and isinstance(field[0], list) else []

    async def discover(self):
        self.models = {"unet": await self.options("UnetLoaderGGUF", "unet_name"),
                       "clip": await self.options("CLIPLoader", "clip_name"),
                       # ComfyUI always lists a built-in "pixel_space" VAE; it is not a usable VAE for this model
                       "vae": [v for v in await self.options("VAELoader", "vae_name") if v != "pixel_space"]}
        self.sched = await self.required("Ideogram4Scheduler")
        self.loras = await self.options("LoraLoader", "lora_name")
        self._lora_checked = time.time()
        w = []
        if not self.sched:
            w.append("The Ideogram nodes are missing. Update ComfyUI to 0.48.0 or newer.")
        if not self.models["unet"]:
            w.append("No diffusion model (the .gguf file) found in ComfyUI/models/unet.")
        if not self.models["clip"]:
            w.append("No text encoder (qwen3vl_8b_int8_convrot.safetensors) found in ComfyUI/models/text_encoders.")
        if not self.models["vae"]:
            w.append("No VAE (flux2-vae.safetensors) found in ComfyUI/models/vae.")
        self.blocking = not (self.sched and all(self.models.values()))
        self.device = await self.device_info()
        if self.cfg.use_cpu:
            w.append("Running on the CPU: expect many minutes per image. Start with 512x512 and 6-8 steps.")
        self.warnings = w

    async def device_info(self):
        try:
            async with self.session.get(f"{self.base}/system_stats", timeout=aiohttp.ClientTimeout(total=5)) as r:
                d = await r.json()
            dev = (d.get("devices") or [{}])[0]
            return {"type": str(dev.get("type", "")).lower(), "name": str(dev.get("name", ""))}
        except Exception:
            return {"type": "", "name": ""}

    async def refresh_loras(self):
        if self.ready and time.time() - self._lora_checked > 10:
            self._lora_checked = time.time()
            self.loras = await self.options("LoraLoader", "lora_name")

    def magic_lora(self):
        return next((l for l in self.loras if "magic_prompt" in l), None)

    def defaults(self):
        pick = lambda items, *needles: next((i for n in needles for i in items if n in i), items[0] if items else "")
        return {"unet": pick(self.models["unet"], "Q4_K_M"), "clip": pick(self.models["clip"], "qwen3vl_8b_int8"),
                "vae": pick(self.models["vae"], "flux2")}

    # ------------------------------------------------------------ ComfyUI API
    async def upload(self, raw: bytes, kind: str) -> str:
        form = aiohttp.FormData()
        form.add_field("image", raw, filename=f"studio_{uuid.uuid4().hex[:12]}.{'jpg' if kind == 'jpeg' else kind}",
                       content_type="application/octet-stream")
        form.add_field("overwrite", "true")
        async with self.session.post(f"{self.base}/upload/image", data=form, timeout=aiohttp.ClientTimeout(total=120)) as r:
            if r.status != 200:
                raise BackendError("Could not hand an image to ComfyUI")
            j = await r.json()
        return (j["subfolder"] + "/" if j.get("subfolder") else "") + j["name"]

    async def submit(self, workflow) -> str:
        async with self.session.post(f"{self.base}/prompt", json={"prompt": workflow, "client_id": self.client_id},
                                     timeout=aiohttp.ClientTimeout(total=60)) as r:
            body = await r.text()
            if r.status != 200:
                raise BackendError("ComfyUI rejected the workflow: " + body[:600])
        return json.loads(body)["prompt_id"]

    async def history(self, pid):
        async with self.session.get(f"{self.base}/history/{pid}", timeout=aiohttp.ClientTimeout(total=15)) as r:
            return (await r.json()).get(pid)

    async def view(self, file) -> bytes:
        params = {"filename": file["filename"], "subfolder": file.get("subfolder", ""), "type": file.get("type", "output")}
        async with self.session.get(f"{self.base}/view", params=params, timeout=aiohttp.ClientTimeout(total=120)) as r:
            if r.status != 200:
                raise BackendError("ComfyUI could not return the finished image")
            return await r.read()

    async def interrupt(self, pid, timeout=10):
        for path, body in (("/interrupt", {"prompt_id": pid}), ("/queue", {"delete": [pid]})):
            try:
                async with self.session.post(f"{self.base}{path}", json=body, timeout=aiohttp.ClientTimeout(total=timeout)):
                    pass
            except Exception:
                log.warning("could not call %s", path)

    async def active_ids(self):
        """Prompt ids ComfyUI is running or has queued."""
        async with self.session.get(f"{self.base}/queue", timeout=aiohttp.ClientTimeout(total=3)) as r:
            d = await r.json()
        return {str(x[1]) for key in ("queue_running", "queue_pending") for x in d.get(key, [])}

    async def stop_prompt(self, pid, grace):
        """Make sure ComfyUI is really no longer working on `pid`, and say how that happened.

        ComfyUI's interrupt is only a flag that is looked at between sampler steps; one that arrives before the prompt
        has started executing is dropped, and a step on a slow machine can take minutes. So: send it again and again,
        check ComfyUI's own queue to confirm, and if it will not stop within `grace` seconds kill ComfyUI itself
        (only when this program started it). Returns "stopped", "killed" or "stuck"."""
        deadline = time.time() + grace
        while True:
            await self.interrupt(pid, timeout=2)           # a hung ComfyUI must not hold us up
            await asyncio.sleep(0.25)
            try:
                if pid not in await self.active_ids():
                    return "stopped"
            except Exception:
                pass                                       # ComfyUI busy or gone: keep trying until the deadline
            if time.time() >= deadline:
                break
            await asyncio.sleep(0.25)
        if self.owned:
            log.warning("ComfyUI did not stop prompt %s within %ss: restarting it", pid, grace)
            await self.hard_restart()
            return "killed"
        log.warning("ComfyUI did not stop prompt %s and was not started by this program, so it is left running", pid)
        return "stuck"

    async def hard_restart(self):
        self.set("restarting", "Stopping ComfyUI…")      # tells the watchdog to leave it alone
        await self.stop_proc()
        await self.start()

    async def ws_loop(self, on_progress):
        url = f"ws://127.0.0.1:{self.cfg.comfy_port}/ws?clientId={self.client_id}"
        while True:
            try:
                async with self.session.ws_connect(url, heartbeat=30) as ws:
                    async for msg in ws:
                        if msg.type != aiohttp.WSMsgType.TEXT:
                            continue
                        d = json.loads(msg.data)
                        if d.get("type") == "progress":
                            data = d["data"]
                            on_progress(data.get("prompt_id"), int(data["value"]), int(data["max"]), data.get("node"))
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(2)

    async def stop(self):
        if self.owned:
            await self.stop_proc()
        elif self.log_fh:
            self.log_fh.close()
