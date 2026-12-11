"""Pure-logic tests: configuration, workflows, validation, storage."""
import base64
import tempfile
import unittest
from pathlib import Path

from ideogram_studio import config, images, store, validate, workflows
from ideogram_studio.config import Config
from tests.common import PNG

AV = {"unet": ["a.gguf"], "clip": ["e.safetensors"], "vae": ["v.safetensors"]}
DEFAULTS = {"unet": "a.gguf", "clip": "e.safetensors", "vae": "v.safetensors"}
DATA = "data:image/png;base64," + base64.b64encode(PNG).decode()
SCHED = {"steps": 0, "width": 0, "height": 0, "mu": 0, "std": 0}


def cfg(**kw):
    return Config(root=Path("/tmp/x"), output=Path("/tmp/y"), **kw)


def parse(body, **kw):
    return validate.parse_job(body, cfg(), AV, DEFAULTS, kw.get("lora"))


class ConfigTests(unittest.TestCase):
    def test_refuses_open_server_without_password(self):
        with self.assertRaises(SystemExit):
            config.parse(["--host", "0.0.0.0"])

    def test_allows_open_server_with_token_or_override(self):
        self.assertEqual(config.parse(["--host", "0.0.0.0", "--token", "x"]).host, "0.0.0.0")
        self.assertTrue(config.parse(["--host", "0.0.0.0", "--insecure-no-auth"]).insecure)

    def test_loopback_default(self):
        self.assertTrue(config.parse([]).loopback)


class WorkflowTests(unittest.TestCase):
    base = {"mode": "create", "prompt": "hi", "steps": 12, "seed": 5, "width": 1024, "height": 768,
            "models": {"unet": "a", "clip": "b", "vae": "c"}}

    def test_create_graph_is_complete_and_wired(self):
        wf = workflows.build(dict(self.base), {}, SCHED)
        self.assertEqual({n["class_type"] for n in wf.values()} >= {"UnetLoaderGGUF", "CLIPLoader", "VAELoader", "SamplerCustomAdvanced", "SaveImage"}, True)
        for n in wf.values():              # every link points to a node that exists
            for v in n["inputs"].values():
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                    self.assertIn(v[0], wf)
        self.assertEqual(wf["6"]["inputs"]["width"], 1024)

    def test_scheduler_only_gets_inputs_it_declares(self):
        wf = workflows.build(dict(self.base), {}, {"steps": 0, "mu": 0, "std": 0})
        self.assertNotIn("width", wf["6"]["inputs"])

    def test_edit_with_mask_and_references(self):
        p = dict(self.base, mode="edit")
        names = {"src": "s.png", "mask": "m.png", "refs": [("r1.png", 512, 512), ("r2.png", 512, 512)]}
        wf = workflows.build(p, names, SCHED)
        types = [n["class_type"] for n in wf.values()]
        self.assertEqual(types.count("ReferenceLatent"), 3)           # source + 2 references
        self.assertIn("ImageCompositeMasked", types)                  # mask restores everything outside the brush
        self.assertEqual(wf["16"]["inputs"]["images"], ["17", 0])
        for n in wf.values():
            for v in n["inputs"].values():
                if isinstance(v, list) and len(v) == 2 and isinstance(v[0], str):
                    self.assertIn(v[0], wf, n["class_type"])

    def test_edit_without_mask_saves_snapback(self):
        wf = workflows.build(dict(self.base, mode="edit"), {"src": "s.png", "mask": None, "refs": []}, SCHED)
        self.assertEqual(wf["16"]["inputs"]["images"], ["15", 0])

    def test_expand_returns_only_the_caption_nodes(self):
        wf = workflows.build(dict(self.base, mode="expand"), {}, SCHED, lora="l.safetensors", magic_tokens=300)
        self.assertEqual(wf["31"]["inputs"]["max_length"], 300)
        self.assertNotIn("SaveImage", [n["class_type"] for n in wf.values()])

    def test_fit(self):
        w, h = workflows.fit(4000, 3000, 1048576)
        self.assertTrue(w * h <= 1048576 and w % 16 == 0 and h % 16 == 0)
        self.assertAlmostEqual(w / h, 4 / 3, delta=0.05)
        self.assertEqual(workflows.fit(300, 300, 1048576), (288, 288))      # never enlarged
        self.assertEqual(workflows.fit(10, 10, 1048576), (256, 256))        # lower bound


class ValidationTests(unittest.TestCase):
    def bad(self, body, msg, **kw):
        with self.assertRaises(validate.ValidationError) as c:
            parse(body, **kw)
        self.assertIn(msg, str(c.exception))

    def test_defaults_and_clamping(self):
        p = parse({"prompt": "  a cat  ", "width": 1000, "height": 700})
        self.assertEqual((p["prompt"], p["width"], p["height"], p["steps"]), ("a cat", 992, 688, 12))
        self.assertTrue(1 <= p["seed"] <= 2**31 - 1)

    def test_rejects_bad_input(self):
        self.bad([], "JSON object")
        self.bad({"prompt": ""}, "Write a prompt")
        self.bad({"prompt": "x" * 4001}, "too long")
        self.bad({"prompt": "x", "steps": 0}, "steps")
        self.bad({"prompt": "x", "steps": "abc"}, "steps")
        self.bad({"prompt": "x", "steps": True}, "steps")
        self.bad({"prompt": "x", "width": 100000}, "width")
        self.bad({"prompt": "x", "mode": "hack"}, "mode")
        self.bad({"prompt": "x", "models": {"unet": "../../etc/passwd"}}, "Unknown diffusion model")
        self.bad({"prompt": "x", "mode": "edit"}, "Choose an image")
        self.bad({"prompt": "x", "magic": True}, "Magic Prompt needs")

    def test_no_models_installed_is_explained(self):
        with self.assertRaises(validate.ValidationError) as c:
            validate.parse_job({"prompt": "x"}, cfg(), {"unet": [], "clip": ["e"], "vae": ["v"]}, {}, None)
        self.assertIn("No diffusion model", str(c.exception))

    def test_images_are_checked(self):
        self.bad({"prompt": "x", "image": "data:text/plain;base64,aGk="}, "PNG, JPEG or WebP")
        self.bad({"prompt": "x", "image": "not a data url"}, "not valid image data")
        self.bad({"prompt": "x", "image": "data:image/png;base64,!!!"}, "not valid image data")
        big = "data:image/png;base64," + base64.b64encode(PNG + b"0" * (26 * 1024 * 1024)).decode()
        self.bad({"prompt": "x", "image": big}, "larger than 25 MB")
        refs = [{"data": DATA}] * 4
        self.bad({"prompt": "x", "image": DATA, "refs": refs}, "up to 3")

    def test_edit_size_follows_image(self):
        p = parse({"prompt": "x", "mode": "edit", "image": DATA, "refs": [{"data": DATA}], "mask": DATA})
        self.assertEqual(len(p["images"]["refs"]), 1)
        self.assertIsNotNone(p["images"]["mask"])
        self.assertGreaterEqual(p["width"], 256)

    def test_mask_ignored_outside_edit(self):
        p = parse({"prompt": "x", "mode": "create", "image": DATA, "mask": DATA})
        self.assertIsNone(p["images"]["mask"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = store.Store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_list_page_delete(self):
        names = [self.s.save(PNG, f"2026121{i}-000000-1", {"prompt": str(i)}) for i in range(5)]
        page = self.s.list(limit=2)
        self.assertEqual([i["image"] for i in page["items"]], [names[4], names[3]])
        self.assertEqual(page["total"], 5)
        page2 = self.s.list(limit=2, before=page["next"])
        self.assertEqual([i["image"] for i in page2["items"]], [names[2], names[1]])
        self.assertIsNone(self.s.list(limit=10)["next"])
        self.assertTrue(self.s.delete(names[0]))
        self.assertFalse(self.s.delete(names[0]))
        self.assertEqual(self.s.info(names[4]), {"prompt": "4"})

    def test_same_second_same_seed_does_not_overwrite(self):
        a = self.s.save(PNG, "20261211-000000-9", {})
        b = self.s.save(PNG, "20261211-000000-9", {})
        self.assertNotEqual(a, b)

    def test_names_are_validated(self):
        for bad in ("../x.png", "a/b.png", ".hidden.png", "x.jpg", "", None, "a\x00.png"):
            self.assertIsNone(self.s.path(bad), bad)
        self.assertIsNotNone(self.s.path("20261211-000000-9.png"))

    def test_atomic_write_leaves_no_temp_files(self):
        self.s.save(PNG, "20261211-000000-9", {})
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir() if p.name.endswith(".tmp")], [])

    def test_purge_old_images(self):
        import os, time
        n = self.s.save(PNG, "20200101-000000-1", {})
        old = time.time() - 40 * 86400
        os.utime(Path(self.tmp.name) / n, (old, old))
        keep = self.s.save(PNG, "20261211-000000-2", {})
        self.assertEqual(self.s.purge(30), 1)
        self.assertEqual([i["image"] for i in self.s.list()["items"]], [keep])

    @unittest.skipIf(images.Image is None, "Pillow not installed")
    def test_thumbnail_is_created(self):
        n = self.s.save(PNG, "20261211-000000-9", {})
        self.assertTrue(self.s.thumb_path(n).exists())
        self.s.delete(n)
        self.assertFalse(self.s.thumb_path(n).exists())


if __name__ == "__main__":
    unittest.main()
