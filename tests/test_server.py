"""End-to-end tests: the real app against a fake ComfyUI."""
import asyncio
import base64
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from aiohttp.test_utils import TestClient, TestServer

from image_studio import images
from image_studio.app import STUDIO, make_app
from image_studio.config import Config
from tests.common import PNG
from tests.fake_comfy import FakeComfy

DATA = "data:image/png;base64," + base64.b64encode(PNG).decode()


class Harness(unittest.IsolatedAsyncioTestCase):
    token = ""
    cfg_host = "127.0.0.1"
    with_lora = True
    delay = 0.15

    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.fake = FakeComfy(self.root, with_lora=self.with_lora, delay=self.delay)
        self.fake_server = TestServer(self.fake.app)
        await self.fake_server.start_server()
        self.cfg = Config(root=self.root, output=self.root / "out", comfy_port=self.fake_server.port, no_backend=True,
                          token=self.token, host=self.cfg_host, poll_interval=0.02, watchdog_interval=0.2,
                          job_timeout=30, max_queue=3, stop_grace=0.6)
        self.client = TestClient(TestServer(make_app(self.cfg)))
        await self.client.start_server()
        await self.until(self.status_is("ready"), 10, "backend never became ready")

    async def asyncTearDown(self):
        await self.client.close()
        await self.fake_server.close()
        self.tmp.cleanup()

    @property
    def auth(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    async def api(self, method, path, **kw):
        kw.setdefault("headers", {})
        kw["headers"] = {**self.auth, **kw["headers"]}
        return await self.client.request(method, path, **kw)

    async def status(self):
        return await (await self.api("GET", "/api/status")).json()

    def status_is(self, state):
        async def check():
            return (await self.status())["backend"]["state"] == state
        return check

    async def until(self, cond, timeout=10, msg="timed out"):
        end = time.time() + timeout
        while time.time() < end:
            r = cond()
            if asyncio.iscoroutine(r):
                r = await r
            if r:
                return
            await asyncio.sleep(0.03)
        self.fail(msg)

    async def submit(self, **body):
        body.setdefault("prompt", "a red fox")
        r = await self.api("POST", "/api/jobs", json=body)
        return r.status, await r.json()

    async def job(self, jid):
        return await (await self.api("GET", f"/api/jobs/{jid}")).json()

    async def finished(self, jid, timeout=10):
        out = {}

        async def check():
            out.update(await self.job(jid))
            return out["state"] in ("done", "error", "cancelled")
        await self.until(check, timeout, f"job {jid} did not finish: {out}")
        return out


class JobFlowTests(Harness):
    async def test_create_end_to_end(self):
        st, body = await self.submit(prompt="a red fox", steps=8, seed=42, width=1024, height=768)
        self.assertEqual(st, 202)
        self.assertEqual(body["seed"], 42)
        job = await self.finished(body["id"])
        self.assertEqual(job["state"], "done", job)
        name = job["image"]
        r = await self.api("GET", f"/images/{name}")
        self.assertEqual((r.status, await r.read()), (200, PNG))
        self.assertEqual((await self.api("GET", f"/thumbs/{name}")).status, 200)
        hist = await (await self.api("GET", "/api/history")).json()
        self.assertEqual([i["image"] for i in hist["items"]], [name])
        self.assertEqual(hist["items"][0]["info"]["seed"], 42)
        self.assertEqual(hist["items"][0]["info"]["size"], "1024×768")
        self.assertEqual(list((self.root / "ComfyUI" / "output").iterdir()), [])     # ComfyUI's duplicate removed

    async def test_progress_comes_from_comfyui(self):
        self.fake.delay = 1.2
        _, body = await self.submit()
        seen, msgs = set(), set()

        async def check():
            j = await self.job(body["id"])
            msgs.add(j["message"])
            if j["max"]:
                seen.add((j["step"], j["max"]))
            return j["state"] == "done"
        await self.until(check, 10)
        self.assertTrue(any(s > 0 and m == 3 for s, m in seen), seen)
        self.assertTrue(all(m == 3 for _, m in seen), f"progress from other nodes leaked into the job: {seen}")
        self.assertIn("Preparing prompt…", msgs)

    async def test_status_reports_the_device_and_whether_setup_is_needed(self):
        st = await self.status()
        self.assertEqual(st["device"]["type"], "cuda")
        self.assertIn("Fake GPU", st["device"]["name"])
        self.assertFalse(st["blocking"])
        self.fake.no_models = True                       # model files not there yet ...
        r = await self.api("POST", "/api/backend/recheck")
        body = await r.json()
        self.assertTrue(body["blocking"])
        self.assertTrue(any("No diffusion model" in w for w in body["warnings"]), body)
        self.assertTrue(any("No VAE" in w for w in body["warnings"]), body)      # the built-in "pixel_space" does not count
        self.assertNotIn("pixel_space", (await self.status())["models"]["vae"])
        self.assertTrue((await self.status())["blocking"])
        self.fake.no_models = False                      # ... the user copies them in and clicks "Check again"
        self.assertFalse((await (await self.api("POST", "/api/backend/recheck")).json())["blocking"])
        self.assertEqual((await self.status())["warnings"], [])

    async def test_finished_images_remember_how_long_they_took(self):
        _, body = await self.submit()
        job = await self.finished(body["id"])
        hist = await (await self.api("GET", "/api/history")).json()
        self.assertIsInstance(hist["items"][0]["info"]["seconds"], int)
        self.assertEqual(hist["items"][0]["image"], job["image"])

    async def test_magic_prompt_progress_is_tokens_then_steps(self):
        self.fake.delay = 1.2
        _, body = await self.submit(magic=True)
        seen = []

        async def check():
            j = await self.job(body["id"])
            if j["max"] and (not seen or seen[-1] != (j["step"], j["max"], j["unit"])):
                seen.append((j["step"], j["max"], j["unit"]))
            return j["state"] == "done"
        await self.until(check, 15)
        units = [u for _, _, u in seen]
        self.assertIn("tokens", units, seen)
        self.assertEqual(units[-1], "steps", seen)                             # the real steps are shown once sampling starts
        self.assertTrue(all((m == 2048) == (u == "tokens") for _, m, u in seen), seen)   # nothing mislabelled
        self.assertEqual(seen[-1][:2], (3, 3))

    async def test_edit_with_mask_and_reference_cleans_up_uploads(self):
        _, body = await self.submit(mode="edit", prompt="change it", image=DATA, mask=DATA, refs=[{"data": DATA}])
        job = await self.finished(body["id"])
        self.assertEqual(job["state"], "done", job)
        self.assertEqual(len(self.fake.uploads), 3)
        self.assertEqual(list((self.root / "ComfyUI" / "input").iterdir()), [])
        graph = list(self.fake.prompts.values())[0]
        self.assertIn("ImageCompositeMasked", [n["class_type"] for n in graph.values()])
        self.assertEqual(job["info"]["masked"], True)
        self.assertEqual(job["info"]["refs"], 1)

    async def test_expand_returns_the_caption_and_no_image(self):
        _, body = await self.submit(mode="expand", prompt="a fox")
        job = await self.finished(body["id"])
        self.assertEqual(job["state"], "done", job)
        self.assertIn("expanded caption", job["expanded"])
        self.assertIsNone(job["image"])
        self.assertEqual((await (await self.api("GET", "/api/history")).json())["total"], 0)

    async def test_comfyui_error_reaches_the_user(self):
        _, body = await self.submit(prompt="please FAIL")
        job = await self.finished(body["id"])
        self.assertEqual((job["state"], job["message"]), ("error", "Out of memory (fake)"))
        self.assertEqual((await self.status())["queue"]["active"], 0)

    async def test_jobs_run_one_at_a_time_and_report_their_place(self):
        self.fake.hold.clear()
        ids = [(await self.submit(prompt=f"job {i}"))[1]["id"] for i in range(3)]
        st, body = await self.submit(prompt="one too many")
        self.assertEqual(st, 429)
        self.assertIn("queue is full", body["error"])
        await self.until(lambda: self.running(ids[0]), 5, "first job never started")
        self.assertEqual([(await self.job(i))["ahead"] for i in ids[1:]], [1, 2])
        active = await (await self.api("GET", "/api/jobs")).json()
        self.assertEqual({j["id"] for j in active}, set(ids))
        self.fake.hold.set()
        for i in ids:
            self.assertEqual((await self.finished(i))["state"], "done")
        self.assertEqual(len(self.fake.prompts), 3)

    def running(self, jid):
        async def check():
            return (await self.job(jid))["state"] == "running"
        return check()

    async def test_cancel_a_queued_job(self):
        self.fake.hold.clear()
        a = (await self.submit(prompt="a"))[1]["id"]
        b = (await self.submit(prompt="b"))[1]["id"]
        await self.until(lambda: self.running(a), 5)
        r = await self.api("POST", f"/api/jobs/{b}/cancel")
        self.assertEqual((await r.json())["state"], "cancelled")
        self.fake.hold.set()
        await self.finished(a)
        await asyncio.sleep(0.2)
        self.assertEqual(len(self.fake.prompts), 1)                 # b never reached ComfyUI
        self.assertEqual((await (await self.api("GET", "/api/history")).json())["total"], 1)

    async def test_cancel_a_running_job_stops_only_that_prompt(self):
        self.fake.hold.clear()
        a = (await self.submit(prompt="a"))[1]["id"]
        await self.until(lambda: self.running(a), 5)
        await self.until(lambda: self.job_has_prompt(a), 5)
        pid = next(iter(self.fake.prompts))
        r = await self.api("POST", f"/api/jobs/{a}/cancel")
        body = await r.json()
        self.assertEqual((body["state"], body["stopping"]), ("running", True))   # not "cancelled" until ComfyUI confirms
        job = await self.finished(a)
        self.assertEqual((job["state"], job["message"]), ("cancelled", "Cancelled"))
        self.assertIn(pid, self.fake.interrupted)
        self.assertIn(pid, self.fake.deleted)
        self.assertNotIn(pid, self.fake.running)
        self.fake.hold.set()
        c = (await self.submit(prompt="c"))[1]["id"]                # the queue keeps working afterwards
        self.assertEqual((await self.finished(c))["state"], "done")

    async def hold_and_stop_with_ignored_interrupt(self):
        """a is running in a ComfyUI that ignores /interrupt, b is waiting behind it, then Stop is pressed on a."""
        backend = self.client.app[STUDIO]["backend"]
        backend.owned = True
        killed = []

        async def fake_kill():                                       # stands in for killing and restarting ComfyUI
            killed.append(time.time())
            self.fake.honor_interrupt = True                         # the old process is gone
        backend.hard_restart = fake_kill
        self.fake.hold.clear()
        self.fake.honor_interrupt = False
        a = (await self.submit(prompt="a"))[1]["id"]
        b = (await self.submit(prompt="b"))[1]["id"]
        await self.until(lambda: self.running(a), 5)
        await self.until(lambda: self.job_has_prompt(a), 5)
        await self.api("POST", f"/api/jobs/{a}/cancel")
        return a, b, killed

    async def test_stop_kills_comfyui_when_it_ignores_the_interrupt(self):
        a, b, killed = await self.hold_and_stop_with_ignored_interrupt()
        await asyncio.sleep(0.3)
        mid = await self.job(a)
        self.assertEqual((mid["state"], mid["stopping"]), ("running", True))    # still being stopped, not "cancelled"
        self.assertEqual(len(self.fake.prompts), 1)                              # and b has NOT been sent on top of it
        done = await self.finished(a)
        self.assertEqual(done["state"], "cancelled")
        self.assertIn("restarted", done["message"])
        self.assertEqual(len(killed), 1)
        self.fake.hold.set()
        self.assertEqual((await self.finished(b))["state"], "done")              # b runs only after the old one is gone

    async def test_stop_leaves_an_external_comfyui_alone(self):
        a, b, killed = await self.hold_and_stop_with_ignored_interrupt()
        self.client.app[STUDIO]["backend"].owned = False
        done = await self.finished(a)
        self.assertEqual(done["state"], "cancelled")
        self.assertIn("still finishing", done["message"])
        self.assertEqual(killed, [])                                             # not ours to kill
        self.fake.hold.set()
        await self.finished(b)

    async def test_stop_while_queued_behind_a_stopping_job_is_fine(self):
        a, b, killed = await self.hold_and_stop_with_ignored_interrupt()
        r = await self.api("POST", f"/api/jobs/{b}/cancel")
        self.assertEqual((await r.json())["state"], "cancelled")
        self.assertEqual((await self.finished(a))["state"], "cancelled")
        self.fake.hold.set()
        await asyncio.sleep(0.2)
        self.assertEqual(len(self.fake.prompts), 1)                              # b never reached ComfyUI

    def job_has_prompt(self, jid):
        async def check():
            return bool(self.fake.prompts)
        return check()

    async def test_unknown_job(self):
        self.assertEqual((await self.api("GET", "/api/jobs/nope")).status, 404)
        self.assertEqual((await self.api("POST", "/api/jobs/nope/cancel")).status, 404)

    async def test_bad_requests_are_rejected_with_a_message(self):
        r = await self.api("POST", "/api/jobs", data="{not json", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status, 400)
        st, body = await self.submit(steps=0)
        self.assertEqual(st, 400)
        self.assertIn("steps", body["error"])
        st, body = await self.submit(models={"unet": "../../secret"})
        self.assertIn("Unknown diffusion model", body["error"])
        self.assertEqual(len(self.fake.prompts), 0)

    async def test_gallery_paging_delete_and_path_traversal(self):
        names = []
        for i in range(3):
            _, b = await self.submit(prompt=f"p{i}", seed=100 + i)
            names.append((await self.finished(b["id"]))["image"])
            await asyncio.sleep(1.05)                                # names carry a one-second timestamp
        page = await (await self.api("GET", "/api/history?limit=2")).json()
        self.assertEqual(len(page["items"]), 2)
        self.assertEqual(page["total"], 3)
        rest = await (await self.api("GET", f"/api/history?limit=2&before={page['next']}")).json()
        self.assertEqual(len(rest["items"]), 1)
        self.assertEqual((await self.api("DELETE", f"/api/history/{names[0]}")).status, 200)
        self.assertEqual((await self.api("DELETE", f"/api/history/{names[0]}")).status, 404)
        for bad in ("..%2f..%2fetc%2fpasswd", "%2e%2e%2fsecret.png", ".hidden.png", "x.txt"):
            self.assertEqual((await self.api("GET", f"/images/{bad}")).status, 404, bad)
        self.assertEqual((await self.api("GET", "/api/history?before=../x")).status, 400)
        self.assertEqual((await self.api("GET", "/api/history?limit=abc")).status, 400)

    async def test_backend_loss_is_detected_and_new_jobs_are_refused(self):
        for ws in list(self.fake.sockets):          # otherwise the server waits for the open WebSocket
            await ws.close()
        await self.fake_server.close()
        await self.until(self.status_is("failed"), 8, "watchdog never noticed ComfyUI went away")
        st, body = await self.submit()
        self.assertEqual(st, 409)
        self.assertIn("not ready", body["error"])


class NoLoraTests(Harness):
    with_lora = False

    async def test_magic_prompt_is_reported_unavailable_and_refused(self):
        self.assertFalse((await self.status())["magic"]["available"])
        st, body = await self.submit(magic=True)
        self.assertEqual(st, 400)
        self.assertIn("LoRA", body["error"])


class SecurityTests(Harness):
    async def test_unexpected_host_header_is_refused(self):
        r = await self.client.get("/api/status", headers={"Host": "evil.example"})
        self.assertEqual(r.status, 421)

    async def test_cross_site_writes_are_refused(self):
        for headers in ({"Origin": "http://evil.example"}, {"Origin": "null"}, {"Sec-Fetch-Site": "cross-site"}):
            r = await self.api("POST", "/api/jobs", json={"prompt": "x"}, headers=headers)
            self.assertEqual(r.status, 403, headers)
        origin = f"http://{self.client.server.host}:{self.client.server.port}"
        r = await self.api("POST", "/api/jobs", json={"steps": 0, "prompt": "x"}, headers={"Origin": origin})
        self.assertEqual(r.status, 400)                              # same-origin is let through to validation

    async def test_security_headers_on_every_response(self):
        for path in ("/api/status", "/nope", "/healthz"):
            r = await self.api("GET", path)
            self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff", path)
            self.assertEqual(r.headers["X-Frame-Options"], "DENY", path)
            self.assertIn("default-src 'none'", r.headers["Content-Security-Policy"], path)
        self.assertEqual((await self.api("GET", "/api/status")).headers["Cache-Control"], "no-store")

    async def test_health_check_is_open_and_tells_nothing(self):
        r = await self.client.get("/healthz")
        self.assertEqual((r.status, await r.json()), (200, {"ok": True}))

    async def test_index_is_served_with_its_assets_and_no_inline_script(self):
        r = await self.client.get("/")
        self.assertEqual(r.status, 200)
        self.assertIn("text/html", r.headers["Content-Type"])
        page = await r.text()
        import re
        self.assertEqual(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page), [], "inline <script> would be blocked by the CSP")
        self.assertNotRegex(page, r"\son[a-z]+=")                      # no inline event handlers either
        for path in ("/static/app.js", "/static/app.css"):
            a = await self.client.get(path)
            self.assertEqual(a.status, 200, path)
            self.assertEqual(a.headers["Cache-Control"], "no-cache")
        self.assertEqual((await self.client.get("/static/../app.py")).status, 404)
        self.assertEqual((await self.client.get("/static/%2e%2e/app.py")).status, 404)


class AuthTests(Harness):
    token = "s3cret-passw0rd"

    async def test_everything_but_health_needs_the_password(self):
        r = await self.client.get("/api/status")
        self.assertEqual(r.status, 401)
        self.assertEqual((await self.client.get("/api/history")).status, 401)
        self.assertEqual((await self.client.get("/images/x.png")).status, 401)
        page = await self.client.get("/")
        self.assertEqual(page.status, 401)
        self.assertIn('type="password"', await page.text())
        self.assertEqual((await self.client.get("/healthz")).status, 200)

    async def test_bearer_token(self):
        self.assertEqual((await self.client.get("/api/status", headers={"Authorization": "Bearer wrong"})).status, 401)
        r = await self.client.get("/api/status", headers=self.auth)
        self.assertEqual(r.status, 200)
        self.assertTrue((await r.json())["auth"])

    async def test_login_cookie_flow_and_logout(self):
        bad = await self.client.post("/login", data={"token": "nope"})
        self.assertEqual(bad.status, 401)
        self.assertIn("Wrong password", await bad.text())
        ok = await self.client.post("/login", data={"token": self.token}, allow_redirects=False)
        self.assertEqual(ok.status, 303)
        cookie = ok.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotIn(self.token, cookie)                         # the cookie is derived, never the password
        self.assertEqual((await self.client.get("/api/status")).status, 200)     # cookie jar now authenticates
        await self.client.post("/logout")
        self.assertEqual((await self.client.get("/api/status")).status, 401)

    async def test_repeated_wrong_passwords_lock_the_client_out(self):
        for _ in range(8):
            await self.client.post("/login", data={"token": "wrong"})
        r = await self.client.post("/login", data={"token": self.token})
        self.assertEqual(r.status, 429)


class OpenInterfaceTests(Harness):
    token = "s3cret-passw0rd"
    cfg_host = "0.0.0.0"

    async def test_host_header_check_is_skipped_but_the_password_is_not(self):
        r = await self.client.get("/api/status", headers={**self.auth, "Host": "studio.lan:7860"})
        self.assertEqual(r.status, 200)
        r = await self.client.get("/api/status", headers={"Host": "studio.lan:7860"})
        self.assertEqual(r.status, 401)


@unittest.skipIf(images.Image is None, "Pillow not installed")
class ThumbnailFallbackTests(Harness):
    async def test_thumbnail_is_created_lazily_for_old_images(self):
        _, b = await self.submit()
        name = (await self.finished(b["id"]))["image"]
        for t in (self.cfg.output / ".thumbs").iterdir():
            t.unlink()
        r = await self.api("GET", f"/thumbs/{name}")
        self.assertEqual(r.status, 200)
        self.assertTrue(r.headers["Content-Type"].startswith("image/jpeg"))


TOKEN = "hf_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"      # looks real, is not

# A stand-in for tools/download_models.py: reads the token from stdin, reports on what it saw, and plays one scenario.
STUB = r"""
import json, os, sys, time
mode = sys.argv[1]
tok = sys.stdin.readline().strip()
open(os.path.join(sys.argv[2], "stub-saw.json"), "w").write(json.dumps({"argv": sys.argv, "env": dict(os.environ), "token_len": len(tok)}))
def ev(**k): print(json.dumps(k), flush=True)
if mode == "bad":
    ev(event="error", message="Hugging Face refused the request: token " + tok + " is not allowed"); sys.exit(1)
ev(event="plan", files=[{"name": "a.gguf", "total": 100}, {"name": "b.safetensors", "total": 300}])
for name, total in (("a.gguf", 100), ("b.safetensors", 300)):
    for done in (total // 2, total):
        ev(event="progress", name=name, done=done, total=total)
        if mode == "slow": time.sleep(30)
    ev(event="verify", name=name); ev(event="file_done", name=name)
ev(event="done")
"""


class DownloadTests(Harness):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.dl = self.client.app[STUDIO]["setup"]

    def stub(self, mode):
        self.dl.cmd = [sys.executable, "-c", STUB, mode, str(self.root)]

    async def post(self, **body):
        return await self.api("POST", "/api/setup/download", json=body)

    async def finished(self, timeout=10):
        async def check():
            return (await (await self.api("GET", "/api/setup")).json())["state"] not in ("running", "idle")
        await self.until(check, timeout, "the download never finished")
        return await (await self.api("GET", "/api/setup")).json()

    async def test_needs_the_licence_box_and_a_token_that_looks_like_one(self):
        self.stub("ok")
        for body in ({"token": TOKEN}, {"token": TOKEN, "accepted": "yes"}, {"accepted": True},
                     {"token": "abc", "accepted": True}, {"token": "hf_ has spaces in it and is long enough", "accepted": True},
                     {"token": 12345, "accepted": True}):
            r = await self.post(**body)
            self.assertEqual(r.status, 400, body)
        r = await self.api("POST", "/api/setup/download", data=b"not json", headers={"Content-Type": "application/json"})
        self.assertEqual(r.status, 400)
        self.assertEqual((await (await self.api("GET", "/api/setup")).json())["state"], "idle")

    async def test_progress_then_done_and_the_app_rechecks_the_models(self):
        self.fake.no_models = True
        await self.api("POST", "/api/backend/recheck")
        self.assertTrue((await self.status())["blocking"])
        self.fake.no_models = False                       # as if the files had just arrived
        self.stub("ok")
        r = await self.post(token=TOKEN, accepted=True)
        self.assertEqual(r.status, 202)
        view = await self.finished()
        self.assertEqual(view["state"], "done", view)
        self.assertEqual((view["done"], view["total"]), (400, 400))
        self.assertEqual([f["state"] for f in view["files"]], ["done", "done"])
        self.assertFalse((await self.status())["blocking"])

    async def test_a_second_download_is_refused_and_cancel_stops_the_first(self):
        self.stub("slow")
        self.assertEqual((await self.post(token=TOKEN, accepted=True)).status, 202)
        await self.until(lambda: self.dl.files, 5, "no progress seen")
        self.assertEqual((await self.post(token=TOKEN, accepted=True)).status, 409)
        proc = self.dl.proc
        await self.api("POST", "/api/setup/cancel")
        view = await self.finished()
        self.assertEqual(view["state"], "cancelled")
        self.assertIsNotNone(proc.returncode)             # the downloader process is gone

    async def test_the_token_goes_in_on_stdin_only_and_never_comes_back(self):
        self.stub("ok")
        view = await (await self.post(token=TOKEN, accepted=True)).json()
        self.assertNotIn(TOKEN, json.dumps(view))
        await self.finished()
        saw = json.loads((self.root / "stub-saw.json").read_text())
        self.assertEqual(saw["token_len"], len(TOKEN))                # it arrived on stdin ...
        self.assertNotIn(TOKEN, json.dumps(saw["argv"]))              # ... not on the command line ...
        self.assertNotIn(TOKEN, json.dumps(saw["env"]))               # ... and not in the environment
        self.assertNotIn("HF_TOKEN", saw["env"])
        self.assertNotIn(TOKEN, json.dumps(await (await self.api("GET", "/api/setup")).json()))
        self.assertNotIn(TOKEN, json.dumps(await self.status()))

    async def test_errors_are_shown_with_any_token_in_them_hidden(self):
        self.stub("bad")
        await self.post(token=TOKEN, accepted=True)
        view = await self.finished()
        self.assertEqual(view["state"], "error")
        self.assertIn("refused", view["message"])
        self.assertNotIn(TOKEN, json.dumps(view))
        self.stub("ok")                                   # and it can simply be tried again
        self.assertEqual((await self.post(token=TOKEN, accepted=True)).status, 202)
        self.assertEqual((await self.finished())["state"], "done")

    async def test_refuses_when_there_is_not_enough_disk(self):
        self.stub("ok")
        with mock.patch("image_studio.models_setup.shutil.disk_usage", return_value=mock.Mock(free=3_000_000_000)):
            r = await self.post(token=TOKEN, accepted=True)
        self.assertEqual(r.status, 507)
        self.assertIn("free disk", (await r.json())["error"])


class DownloadAuthTests(Harness):
    token = "a long passphrase for the tests"

    async def test_download_endpoints_are_behind_the_password(self):
        for method, path in (("GET", "/api/setup"), ("POST", "/api/setup/download"), ("POST", "/api/setup/cancel")):
            r = await self.client.request(method, path, json={})
            self.assertEqual(r.status, 401, path)


if __name__ == "__main__":
    unittest.main()
