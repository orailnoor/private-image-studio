"""Generated images on disk: atomic writes, paging, thumbnails, retention."""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from pathlib import Path

from . import images

log = logging.getLogger("ideogram.store")
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*\.png$")


class Store:
    def __init__(self, out: Path):
        self.out = Path(out)
        self.thumbs = self.out / ".thumbs"
        self.thumbs.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def valid(self, name) -> bool:
        return isinstance(name, str) and bool(NAME_RE.match(name)) and ".." not in name

    def path(self, name):
        return self.out / name if self.valid(name) else None

    def _atomic(self, dest: Path, data: bytes):
        tmp = dest.with_name("." + dest.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, dest)

    def save(self, data: bytes, stem: str, info: dict) -> str:
        with self._lock:
            name, n = stem + ".png", 1
            while (self.out / name).exists():
                n += 1
                name = f"{stem}-{n}.png"
            self._atomic(self.out / name, data)
            self._atomic((self.out / name).with_suffix(".json"), json.dumps(info).encode())
        try:
            self.ensure_thumb(name)
        except Exception:
            log.warning("could not create a thumbnail for %s", name, exc_info=True)
        return name

    def names(self):
        return sorted((e.name for e in os.scandir(self.out)
                       if e.is_file() and e.name.endswith(".png") and not e.name.startswith(".")), reverse=True)

    def info(self, name):
        side = (self.out / name).with_suffix(".json")
        try:
            data = json.loads(side.read_text())
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def list(self, limit=40, before=None):
        names = self.names()
        total = len(names)
        if before:
            names = [n for n in names if n < before]
        page = names[:limit]
        return {"items": [{"image": n, "info": self.info(n)} for n in page],
                "next": page[-1] if len(names) > limit and page else None, "total": total}

    def delete(self, name) -> bool:
        p = self.path(name)
        if not p or not p.exists():
            return False
        for f in (p, p.with_suffix(".json"), self.thumb_path(name)):
            try:
                f.unlink()
            except FileNotFoundError:
                pass
        return True

    def purge(self, days: int) -> int:
        cutoff, count = time.time() - days * 86400, 0
        for n in self.names():
            try:
                if (self.out / n).stat().st_mtime < cutoff and self.delete(n):
                    count += 1
            except OSError:
                pass
        return count

    def thumb_path(self, name) -> Path:
        return self.thumbs / (Path(name).stem + ".jpg")

    def ensure_thumb(self, name):
        """Path of the thumbnail (created on first use), or None when thumbnails are unavailable."""
        p = self.path(name)
        if not p or not p.exists():
            return None
        t = self.thumb_path(name)
        if t.exists():
            return t
        tmp = t.with_name("." + t.name + ".tmp")
        if not images.make_thumbnail(p, tmp):
            return None
        os.replace(tmp, t)
        return t
