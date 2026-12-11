"""A serial job queue in front of ComfyUI: one generation at a time, with cancel, limits and clean-up."""
from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from datetime import datetime
from pathlib import Path

from . import workflows

log = logging.getLogger("studio.jobs")
FINISHED = ("done", "error", "cancelled")
MAX_KEPT = 200
OUR_FILE = re.compile(r"^PrivateImageStudio(Edit)?_")


class QueueFull(Exception):
    pass


class JobError(RuntimeError):
    pass


class Job:
    def __init__(self, params):
        self.id = uuid.uuid4().hex[:10]
        self.params = params
        self.mode, self.seed = params["mode"], params["seed"]
        self.state, self.message = "queued", "Waiting in the queue…"
        self.progress, self.step, self.max, self.elapsed = None, 0, 0, 0
        self.prompt_id = self.image = self.info = self.expanded = None
        self.progress_nodes = {}                      # graph node id -> "steps" (sampler) or "tokens" (Magic Prompt)
        self.unit = "steps"
        self.cancel_requested = False                 # the user pressed Stop; the job ends once ComfyUI has really stopped
        self.created, self.started, self.finished = time.time(), None, None

    def finish(self, state, message):
        if self.state in FINISHED:
            return
        self.state, self.message, self.finished = state, message, time.time()
        self.params = None            # drop the uploaded image bytes

    def public(self, ahead=None):
        d = {k: getattr(self, k) for k in ("id", "state", "message", "progress", "step", "max", "elapsed",
                                           "image", "info", "expanded", "seed", "mode", "created", "unit")}
        d["ahead"] = ahead              # jobs in front of this one (only while queued)
        d["stopping"] = self.cancel_requested and self.state not in FINISHED
        return d


class JobManager:
    def __init__(self, cfg, backend, store):
        self.cfg, self.backend, self.store = cfg, backend, store
        self.jobs, self.pending, self.current = {}, [], None
        self.queue = asyncio.Queue()

    # ------------------------------------------------------------ public API
    @property
    def active(self):
        return len(self.pending) + (1 if self.current else 0)

    def submit(self, params) -> Job:
        if self.active >= self.cfg.max_queue:
            raise QueueFull(f"The queue is full ({self.cfg.max_queue} jobs). Wait for one to finish or cancel one.")
        job = Job(params)
        self.jobs[job.id] = job
        self.pending.append(job)
        self.queue.put_nowait(job)
        self._evict()
        return job

    def get(self, jid):
        return self.jobs.get(jid)

    def public(self, job):
        ahead = None
        if job.state == "queued" and job in self.pending:
            ahead = self.pending.index(job) + (1 if self.current else 0)
        return job.public(ahead)

    def active_jobs(self):
        return [self.public(j) for j in self.jobs.values() if j.state not in FINISHED]

    async def cancel(self, jid):
        job = self.jobs.get(jid)
        if job is None:
            return None
        if job.state == "queued":
            if job in self.pending:
                self.pending.remove(job)
            job.finish("cancelled", "Cancelled")
        elif job.state == "running" and not job.cancel_requested:
            # Not "cancelled" yet: that only happens once ComfyUI has really stopped (see _halt), so the page never
            # claims a stop while the machine is still busy, and the next job cannot start on top of the old one.
            job.cancel_requested = True
            job.message = "Stopping…"
        return job

    def on_progress(self, pid, value, mx, node=None):
        """ComfyUI reports progress for every node that has a progress bar (the text encoder counts tokens, up to
        thousands). Only the nodes that do the real work drive the counter: the sampler (steps) and Magic Prompt
        (tokens, shown as such, because it can run for a very long time). Events from other nodes are ignored,
        otherwise the UI would show things like "step 7 of 2048"."""
        job = self.current
        if not job or job.state != "running":
            return
        if pid is not None and pid != job.prompt_id:
            return                                   # an interrupted or foreign prompt
        unit = None
        if node is not None and job.progress_nodes:
            unit = job.progress_nodes.get(str(node))
            if unit is None:
                if job.step == 0:
                    job.message = "Preparing prompt…"   # some other node (the text encoder) is working
                return
        if mx <= 0 or value > mx:
            return
        if unit:
            job.unit = unit
        job.message = "Writing caption (Magic Prompt)…" if job.unit == "tokens" else "Generating…"
        job.step, job.max, job.progress = value, mx, value / mx

    # ------------------------------------------------------------ worker
    async def worker(self):
        while True:
            job = await self.queue.get()
            if job.state != "queued":
                continue                                    # cancelled while waiting
            if job in self.pending:
                self.pending.remove(job)
            self.current = job
            try:
                await self.run(job)
            except asyncio.CancelledError:
                job.finish("cancelled", "Stopped")
                raise
            except JobError as e:
                job.finish("error", str(e))
            except Exception as e:
                log.exception("job %s failed", job.id)
                job.finish("error", f"{type(e).__name__}: {e}"[:300])
            finally:
                self.current = None
                job.params = None

    async def run(self, job):
        p = job.params
        job.state, job.message, job.started = "running", "Preparing…", time.time()
        if not self.backend.ready:
            raise JobError("ComfyUI is not ready: " + self.backend.message)
        epoch = self.backend.epoch
        uploaded = []

        async def up(item):
            name = await self.backend.upload(item[0], item[1])
            uploaded.append(name)
            return name

        try:
            imgs = p["images"]
            names = {"src": None, "mask": None, "refs": []}
            if imgs["src"]:
                names["src"] = await up(imgs["src"])
                if imgs["mask"]:
                    names["mask"] = await up(imgs["mask"])
                for raw, kind, (rw, rh) in imgs["refs"]:
                    names["refs"].append((await up((raw, kind)), rw, rh))
            wf = workflows.build(p, names, self.backend.sched, self.backend.magic_lora(), self.cfg.magic_tokens)
            job.progress_nodes = {k: ("tokens" if n["class_type"] == "Ideogram46MagicPrompt" else "steps")
                                  for k, n in wf.items()
                                  if n["class_type"] in ("SamplerCustomAdvanced", "Ideogram46MagicPrompt")}
            if job.cancel_requested:                        # stopped while we were still preparing: nothing to undo
                return job.finish("cancelled", "Cancelled")
            pid = await self.backend.submit(wf)
            job.prompt_id = pid
            if job.cancel_requested:                        # stopped while the prompt was being sent
                await self._halt(job, pid)
                return
            job.message = "Generating…"
            outputs = await self._wait(job, pid, epoch)
            if outputs is None:
                return
            await self._collect(job, p, outputs)
        finally:
            self._remove_inputs(uploaded)

    async def _wait(self, job, pid, epoch):
        lost = None
        while True:
            await asyncio.sleep(self.cfg.poll_interval)
            job.elapsed = int(time.time() - job.started)
            if job.cancel_requested:
                await self._halt(job, pid)
                return None
            if job.elapsed > self.cfg.job_timeout:
                await self.backend.stop_prompt(pid, self.cfg.stop_grace)
                raise JobError(f"Timed out after {self.cfg.job_timeout // 60} minutes")
            if self.backend.epoch != epoch or self.backend.state in ("restarting", "failed"):
                lost = lost or time.time()
                if time.time() - lost > 20 or self.backend.epoch != epoch:
                    raise JobError("ComfyUI stopped or restarted while generating. Try again.")
                continue
            try:
                h = await self.backend.history(pid)
                lost = None
            except Exception:
                lost = lost or time.time()
                if time.time() - lost > 20:
                    raise JobError("Lost the connection to ComfyUI")
                continue
            if not h:
                continue
            status = h.get("status", {})
            if status.get("status_str") == "error":
                msgs = [m[1] for m in status.get("messages", []) if m[0] == "execution_error"]
                raise JobError((msgs[0].get("exception_message") if msgs else None) or "ComfyUI reported an error")
            if status.get("completed") or status.get("status_str") == "success":
                return h.get("outputs", {})

    async def _halt(self, job, pid):
        how = await self.backend.stop_prompt(pid, self.cfg.stop_grace)
        log.info("job %s stopped (%s)", job.id, how)
        job.finish("cancelled", {"stopped": "Cancelled",
                                 "killed": "Cancelled (ComfyUI was restarted to stop it)",
                                 "stuck": "Cancelled, but ComfyUI was not started by this program and is still finishing"}[how])

    async def _collect(self, job, p, outputs):
        file, text = None, None
        for out in outputs.values():
            if out.get("images"):
                file = out["images"][0]
            if out.get("text"):
                text = out["text"][0] if isinstance(out["text"], list) else out["text"]
        secs = int(time.time() - job.started)
        if p["mode"] == "expand":
            job.expanded, job.progress = text or "", 1.0
            return job.finish("done", f"Expanded in {secs}s")
        if file is None:
            raise JobError("ComfyUI finished but returned no image")
        data = await self.backend.view(file)
        info = {"prompt": p["prompt"], "seed": p["seed"], "steps": p["steps"], "size": f"{p['width']}×{p['height']}",
                "mode": p["mode"], "width": p["width"], "height": p["height"], "magic": p["magic"], "seconds": secs,
                "masked": bool(p["images"]["mask"]), "refs": len(p["images"]["refs"]), "expanded": text}
        stem = f"{datetime.now():%Y%m%d-%H%M%S}-{p['seed']}"
        job.image = await asyncio.to_thread(self.store.save, data, stem, info)
        job.info, job.expanded, job.progress = info, text, 1.0
        self._remove_output(file)
        job.finish("done", f"Done in {secs}s")

    # ------------------------------------------------------------ housekeeping
    def _remove_inputs(self, names):
        base = (self.backend.comfy_dir() / "input").resolve()
        for n in names:
            try:
                f = (base / n).resolve()
                if base in f.parents and f.is_file():
                    f.unlink()
            except OSError:
                pass

    def _remove_output(self, file):
        """Our copy is in the gallery folder; drop ComfyUI's duplicate (only files this program made)."""
        if file.get("type", "output") != "output" or not OUR_FILE.match(file.get("filename", "")):
            return
        base = (self.backend.comfy_dir() / "output").resolve()
        try:
            f = (base / file.get("subfolder", "") / file["filename"]).resolve()
            if base in f.parents and f.is_file():
                f.unlink()
        except OSError:
            pass

    def _evict(self):
        if len(self.jobs) <= MAX_KEPT:
            return
        done = sorted((j for j in self.jobs.values() if j.state in FINISHED), key=lambda j: j.finished or 0)
        for j in done[:len(self.jobs) - MAX_KEPT]:
            self.jobs.pop(j.id, None)

    def purge_stale_inputs(self, older_than=86400):
        """Delete uploads left behind by a crash (files named studio_<hex>.<ext> only)."""
        base = self.backend.comfy_dir() / "input"
        pat, cutoff, n = re.compile(r"^studio_[0-9a-f]{8,12}\.(png|jpg|webp)$"), time.time() - older_than, 0
        if base.is_dir():
            for f in base.iterdir():
                try:
                    if pat.match(f.name) and f.stat().st_mtime < cutoff:
                        f.unlink()
                        n += 1
                except OSError:
                    pass
        return n
