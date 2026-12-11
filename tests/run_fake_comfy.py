"""Run the fake ComfyUI used by the tests, so the web UI can be tried without any model files:

    python -m tests.run_fake_comfy --port 8199 --delay 6
    python -m ideogram_studio --no-backend --comfy-port 8199 --port 7899 --root /tmp/fake-ideogram --no-browser

Every "image" it makes is a 1x1 pixel, but progress, Stop, queueing and the setup card all behave like the real thing.
Options: --no-models shows the "setup needed" screen, --cpu reports a CPU device.
"""
import argparse
import tempfile

from aiohttp import web

from tests.fake_comfy import FakeComfy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8199)
    ap.add_argument("--delay", type=float, default=6.0, help="seconds a fake generation takes")
    ap.add_argument("--root", default="/tmp/fake-ideogram")
    ap.add_argument("--no-models", action="store_true")
    ap.add_argument("--cpu", action="store_true")
    a = ap.parse_args()
    fake = FakeComfy(a.root or tempfile.mkdtemp(), delay=a.delay)
    fake.no_models = a.no_models
    if a.cpu:
        fake.device = {"name": "cpu", "type": "cpu"}
    web.run_app(fake.app, host="127.0.0.1", port=a.port, print=lambda *_: None)


if __name__ == "__main__":
    main()
