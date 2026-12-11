"""A tiny stand-in for ComfyUI so the tests need no GPU, models or network."""
import asyncio
import json
import uuid
from pathlib import Path

from aiohttp import web

from tests.common import LORA, PNG


class FakeComfy:
    def __init__(self, root: Path, with_lora=True, delay=0.15):
        self.root, self.with_lora, self.delay = Path(root), with_lora, delay
        (self.root / "ComfyUI" / "input").mkdir(parents=True, exist_ok=True)
        (self.root / "ComfyUI" / "output").mkdir(parents=True, exist_ok=True)
        self.prompts, self.history, self.uploads = {}, {}, []
        self.interrupted, self.deleted, self.sockets = [], [], []
        self.hold = asyncio.Event()      # when cleared, prompts stay "running" until set
        self.hold.set()
        self.device = {"name": "cuda:0 Fake GPU 4090 : cudaMallocAsync", "type": "cuda"}
        self.no_models = False           # True: ComfyUI knows no model files yet
        self.honor_interrupt = True      # False: behave like a ComfyUI that ignores /interrupt
        self.running = set()
        self.app = web.Application()
        r = self.app.router
        r.add_get("/system_stats", self.stats)
        r.add_get("/object_info/{node}", self.object_info)
        r.add_post("/upload/image", self.upload)
        r.add_post("/prompt", self.prompt)
        r.add_get("/history/{pid}", self.get_history)
        r.add_get("/view", self.view)
        r.add_post("/interrupt", self.interrupt)
        r.add_post("/queue", self.queue)
        r.add_get("/queue", self.get_queue)
        r.add_get("/ws", self.ws)

    async def stats(self, request):
        return web.json_response({"system": {}, "devices": [self.device]})

    async def object_info(self, request):
        node = request.match_info["node"]
        none = self.no_models
        req = {
            "UnetLoaderGGUF": {"unet_name": [[] if none else ["Ideogram-4.6-dev-Q4_K_M.gguf", "Ideogram-4.6-dev-Q2_K.gguf"]]},
            "CLIPLoader": {"clip_name": [[] if none else ["qwen3vl_8b_int8_convrot.safetensors"]]},
            "VAELoader": {"vae_name": [["pixel_space"] if none else ["flux2-vae.safetensors", "pixel_space"]]},   # like real ComfyUI
            "LoraLoader": {"lora_name": [[LORA] if self.with_lora else []]},
            "Ideogram4Scheduler": {"steps": ["INT"], "width": ["INT"], "height": ["INT"], "mu": ["FLOAT"], "std": ["FLOAT"]},
        }.get(node)
        return web.json_response({node: {"input": {"required": req}}} if req else {})

    async def upload(self, request):
        form = await request.post()
        f = form["image"]
        name = f.filename
        (self.root / "ComfyUI" / "input" / name).write_bytes(f.file.read())
        self.uploads.append(name)
        return web.json_response({"name": name, "subfolder": "", "type": "input"})

    async def prompt(self, request):
        body = await request.json()
        wf = body["prompt"]
        pid = uuid.uuid4().hex
        self.prompts[pid] = wf
        asyncio.create_task(self._run(pid, wf))
        return web.json_response({"prompt_id": pid})

    async def _run(self, pid, wf):
        self.running.add(pid)
        try:
            await self._execute(pid, wf)
        finally:
            self.running.discard(pid)

    async def _execute(self, pid, wf):
        texts = " ".join(str(n["inputs"].get("text", "")) for n in wf.values() if n["class_type"] == "CLIPTextEncode")
        sampler = next((k for k, n in wf.items() if n["class_type"] == "SamplerCustomAdvanced"), None)
        magic = next((k for k, n in wf.items() if n["class_type"] == "Ideogram46MagicPrompt"), None)
        encoder = next((k for k, n in wf.items() if n["class_type"] == "CLIPTextEncode"), None)

        async def emit(value, mx, node, prompt_id=pid):
            for ws in list(self.sockets):
                await ws.send_str(json.dumps({"type": "progress", "data": {"value": value, "max": mx, "prompt_id": prompt_id, "node": node}}))
        # like the real thing: the text encoder runs first and counts tokens with a huge maximum ...
        for i in range(1, 4):
            await asyncio.sleep(self.delay / 6)
            await emit(400 + i, 2048, encoder)
        # ... Magic Prompt (when used) counts the tokens of its caption ...
        if magic:
            for i in (5, 6, 7):
                await asyncio.sleep(self.delay / 6)
                await emit(i, 2048, magic)
        # ... then the sampler counts steps (a late event from an interrupted earlier prompt is mixed in)
        for i in range(1, 4):
            if sampler:
                await asyncio.sleep(self.delay / 6)
                await emit(i, 3, sampler)
                await emit(9, 2500, sampler, prompt_id="old-prompt")
        while not self.hold.is_set():
            if self.honor_interrupt and pid in self.interrupted:
                break
            await asyncio.sleep(0.01)
        if self.honor_interrupt and pid in self.interrupted:
            return
        if "FAIL" in texts:
            self.history[pid] = {"status": {"status_str": "error", "completed": False, "messages": [
                ["execution_error", {"exception_message": "Out of memory (fake)"}]]}, "outputs": {}}
            return
        outputs = {}
        for nid, n in wf.items():
            if n["class_type"] == "SaveImage":
                fname = f"{n['inputs']['filename_prefix']}_{len(self.history) + 1:05d}_.png"
                (self.root / "ComfyUI" / "output" / fname).write_bytes(PNG)
                outputs[nid] = {"images": [{"filename": fname, "subfolder": "", "type": "output"}]}
            if n["class_type"] == "PreviewAny":
                outputs[nid] = {"text": ['{"caption": "an expanded caption"}']}
        self.history[pid] = {"status": {"status_str": "success", "completed": True, "messages": []}, "outputs": outputs}

    async def get_history(self, request):
        pid = request.match_info["pid"]
        return web.json_response({pid: self.history[pid]} if pid in self.history else {})

    async def view(self, request):
        return web.Response(body=PNG, content_type="image/png")

    async def interrupt(self, request):
        body = await request.json()
        self.interrupted.append(body.get("prompt_id"))
        return web.json_response({})

    async def get_queue(self, request):
        return web.json_response({"queue_running": [[0, p, {}, {}, []] for p in sorted(self.running)], "queue_pending": []})

    async def queue(self, request):
        body = await request.json()
        self.deleted.extend(body.get("delete", []))
        return web.json_response({})

    async def ws(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.sockets.append(ws)
        try:
            async for _ in ws:
                pass
        finally:
            self.sockets.remove(ws)
        return ws
