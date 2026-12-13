"""aiohttp application: routes, wiring and background tasks."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import aiohttp
from aiohttp import web

from . import __version__, validate
from .backend import Backend
from .jobs import JobManager, QueueFull
from .models_setup import Downloader, SetupError
from .security import Security
from .store import Store

log = logging.getLogger("studio.app")
STATIC = Path(__file__).resolve().parent / "static"
_Key = getattr(web, "AppKey", None)        # aiohttp >= 3.9 prefers typed keys
STUDIO = _Key("studio", dict) if _Key else "studio"
TASKS = _Key("tasks", list) if _Key else "tasks"

SIZES = [
    {"name": "Square 1024×1024", "w": 1024, "h": 1024},
    {"name": "Landscape 1344×768", "w": 1344, "h": 768},
    {"name": "Portrait 768×1344", "w": 768, "h": 1344},
    {"name": "Photo 1216×832", "w": 1216, "h": 832},
    {"name": "Photo portrait 832×1216", "w": 832, "h": 1216},
    {"name": "Small 768×768", "w": 768, "h": 768},
]
EXAMPLES = [
    {"name": "Typography poster", "text": 'A minimalist vintage travel poster of a lighthouse at sunset, with the large bold headline "VISIT THE COAST" across the top and small text "Open daily from 9 to 5" at the bottom, flat colours, subtle paper grain.'},
    {"name": "Photoreal portrait", "text": "Candid 35mm photograph of an elderly fisherman mending a net on a wooden pier at golden hour, weathered skin texture, warm low sunlight, shallow depth of field, Kodak Portra 400 film grain."},
    {"name": "Cafe sign", "text": 'A red fox reading a newspaper in a cosy cafe, with the text "OPEN DAILY" painted on the window in gold lettering, warm interior lighting, detailed illustration.'},
    {"name": "Anime landscape", "text": "Anime style wide landscape of a quiet mountain village at dawn, mist between the hills, a small train crossing a stone bridge, soft pastel sky, highly detailed background art."},
]
EDIT_EXAMPLES = [
    "Replace the screen of the device in the first image with the content shown in the second image (describe it here: for example a grid of app icons on a red and blue wallpaper). Keep everything else the same.",
    "Change the sky to a clear starry night with a green aurora.",
    "Make it look like a watercolor painting.",
    'Remove the text and replace it with the words "SALE".',
]


def err(message, status=400):
    return web.json_response({"error": message}, status=status)


def make_app(cfg) -> web.Application:
    sec = Security(cfg)
    per_request = cfg.max_upload_mb * 1024 * 1024 * 4 // 3 + 4096        # base64 overhead
    app = web.Application(middlewares=[sec.middleware], client_max_size=per_request * 5 + (1 << 20))

    async def on_startup(app):
        cfg.output.mkdir(parents=True, exist_ok=True)
        session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60))
        store = Store(cfg.output)
        backend = Backend(cfg, session)
        jobs = JobManager(cfg, backend, store)
        app[STUDIO] = {"session": session, "store": store, "backend": backend, "jobs": jobs,
                       "setup": Downloader(cfg, on_finished=after_download)}
        app[TASKS] = [asyncio.create_task(c) for c in (
            backend.start(), backend.watchdog(), backend.ws_loop(jobs.on_progress), jobs.worker(), janitor(store, jobs))]

    async def janitor(store, jobs):
        while True:
            try:
                if cfg.keep_days:
                    n = await asyncio.to_thread(store.purge, cfg.keep_days)
                    if n:
                        log.info("removed %d images older than %d days", n, cfg.keep_days)
                await asyncio.to_thread(jobs.purge_stale_inputs)
            except Exception:
                log.exception("janitor failed")
            await asyncio.sleep(6 * 3600)

    async def on_cleanup(app):
        studio = app[STUDIO]
        for t in app[TASKS]:
            t.cancel()
        await asyncio.gather(*app[TASKS], return_exceptions=True)
        await studio["setup"].close()
        cur = studio["jobs"].current
        if cur and cur.prompt_id:
            await studio["backend"].interrupt(cur.prompt_id)
        await studio["backend"].stop()
        await studio["session"].close()

    def S():
        return app[STUDIO]

    async def after_download():
        """New model files exist: let ComfyUI see them (restart it if it is ours and still does not)."""
        b = S()["backend"]
        if b.state != "ready":
            return
        await b.discover()
        if b.blocking and b.owned and not S()["jobs"].current:
            log.info("restarting ComfyUI so that it sees the new model files")
            await b.stop_proc()
            asyncio.create_task(b.start())

    async def read_json(request):
        try:
            return await request.json()
        except Exception:
            raise web.HTTPBadRequest(text=json.dumps({"error": "The request body is not valid JSON"}),
                                     content_type="application/json")

    # ---------------------------------------------------------------- pages
    async def index(request):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def healthz(request):
        return web.json_response({"ok": True})

    async def status(request):
        b, jobs = S()["backend"], S()["jobs"]
        if b.ready:
            await b.refresh_loras()
        return web.json_response({
            "version": __version__, "auth": bool(cfg.token),
            "backend": {"state": b.state, "message": b.message}, "warnings": b.warnings,
            "models": b.models, "defaults": b.defaults(),
            "magic": {"available": bool(b.magic_lora()), "lora": b.magic_lora()},
            "device": b.device, "blocking": b.blocking,
            "queue": {"active": jobs.active, "max": cfg.max_queue},
            "limits": {"maxUploadMb": cfg.max_upload_mb, "maxPrompt": validate.MAX_PROMPT, "maxRefs": validate.MAX_REFS},
            "sizes": SIZES, "examples": EXAMPLES, "editExamples": EDIT_EXAMPLES})

    async def restart_backend(request):
        b = S()["backend"]
        if not b.owned and b.state == "ready":
            return err("ComfyUI was started by something else, so it cannot be restarted from here.", 409)
        if S()["jobs"].current:
            return err("A job is running. Cancel it first.", 409)
        await b.stop_proc()
        asyncio.create_task(b.start())
        return web.json_response({"ok": True})

    async def recheck_backend(request):
        """Re-read ComfyUI's model list (after the user copied model files in), without restarting anything."""
        b = S()["backend"]
        if b.state != "ready":
            return err("ComfyUI is not ready yet.", 409)
        await b.discover()
        return web.json_response({"ok": True, "blocking": b.blocking, "warnings": b.warnings})

    # ------------------------------------------------- first-run model download
    async def setup_state(request):
        return web.json_response(S()["setup"].public())

    async def setup_download(request):
        body = await read_json(request)
        if not isinstance(body, dict):
            return err("The request body must be a JSON object")
        try:
            await S()["setup"].start(body.get("token"), body.get("accepted"))
        except SetupError as e:
            return err(str(e), e.status)
        return web.json_response(S()["setup"].public(), status=202)

    async def setup_cancel(request):
        await S()["setup"].cancel()
        return web.json_response({"ok": True})

    # ----------------------------------------------------------------- jobs
    async def create_job(request):
        b, jobs = S()["backend"], S()["jobs"]
        if not b.ready:
            return err("The backend is not ready: " + b.message, 409)
        body = await read_json(request)
        try:
            params = validate.parse_job(body, cfg, b.models, b.defaults(), b.magic_lora())
            job = jobs.submit(params)
        except validate.ValidationError as e:
            return err(str(e), 400)
        except QueueFull as e:
            return err(str(e), 429)
        return web.json_response({"id": job.id, "seed": job.seed, "ahead": jobs.public(job)["ahead"]}, status=202)

    async def list_jobs(request):
        return web.json_response(S()["jobs"].active_jobs())

    async def get_job(request):
        jobs = S()["jobs"]
        job = jobs.get(request.match_info["id"])
        return web.json_response(jobs.public(job)) if job else err("Unknown job", 404)

    async def cancel_job(request):
        job = await S()["jobs"].cancel(request.match_info["id"])
        if not job:
            return err("Unknown job", 404)
        return web.json_response({"ok": True, "state": job.state, "stopping": S()["jobs"].public(job)["stopping"]})

    # -------------------------------------------------------------- gallery
    async def history(request):
        try:
            limit = max(1, min(100, int(request.query.get("limit", 40))))
        except ValueError:
            return err("limit must be a number")
        before = request.query.get("before") or None
        if before and not S()["store"].valid(before):
            return err("Bad cursor")
        return web.json_response(await asyncio.to_thread(S()["store"].list, limit, before))

    async def image(request):
        p = S()["store"].path(request.match_info["name"])
        if not p or not p.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    async def thumb(request):
        store = S()["store"]
        name = request.match_info["name"]
        if not store.path(name):
            raise web.HTTPNotFound()
        t = await asyncio.to_thread(store.ensure_thumb, name)
        target = t or store.path(name)
        if not target or not target.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(target, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    async def delete_image(request):
        if not await asyncio.to_thread(S()["store"].delete, request.match_info["name"]):
            raise web.HTTPNotFound()
        return web.json_response({"ok": True})

    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    app.add_routes([
        web.get("/", index), web.get("/healthz", healthz),
        web.post("/login", sec.login), web.post("/logout", sec.logout),
        web.get("/api/status", status), web.post("/api/backend/restart", restart_backend), web.post("/api/backend/recheck", recheck_backend),
        web.get("/api/setup", setup_state), web.post("/api/setup/download", setup_download), web.post("/api/setup/cancel", setup_cancel),
        web.get("/api/jobs", list_jobs), web.post("/api/jobs", create_job),
        web.get("/api/jobs/{id}", get_job), web.post("/api/jobs/{id}/cancel", cancel_job),
        web.get("/api/history", history), web.delete("/api/history/{name}", delete_image),
        web.get("/images/{name}", image), web.get("/thumbs/{name}", thumb),
        web.static("/static", STATIC, follow_symlinks=False),
    ])
    return app
