"""python -m image_studio"""
from __future__ import annotations

import logging
import logging.handlers
import threading
import webbrowser

from aiohttp import web

from . import __version__, config
from .app import make_app


def main(argv=None):
    cfg = config.parse(argv)
    handlers = [logging.StreamHandler()]
    if cfg.log_file:
        handlers.append(logging.handlers.RotatingFileHandler(cfg.log_file, maxBytes=5_000_000, backupCount=3, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, handlers=handlers, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    url = f"http://{'127.0.0.1' if cfg.host in ('0.0.0.0', '::') else cfg.host}:{cfg.port}"
    print(f"Private Image Studio {__version__} on {url}  ({'password required' if cfg.token else 'no password, local only'})  Ctrl+C to stop", flush=True)
    if not cfg.no_browser and cfg.loopback:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    web.run_app(make_app(cfg), host=cfg.host, port=cfg.port, print=None, access_log=None, shutdown_timeout=15)


if __name__ == "__main__":
    main()
