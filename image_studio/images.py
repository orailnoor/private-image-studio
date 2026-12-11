"""Validation of uploaded images, dimensions and thumbnails."""
from __future__ import annotations

import base64
import binascii
import io
import struct

try:  # Pillow is optional (ComfyUI's venv has it). Without it we skip thumbnails and trust header sizes.
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None

MAX_PIXELS = 64_000_000
THUMB_PX = 360


class ImageError(ValueError):
    pass


def sniff(raw: bytes):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if raw[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "webp"
    return None


def decode_data_url(data_url, max_bytes: int, what: str = "image"):
    """Return (raw_bytes, kind) or raise ImageError."""
    if not isinstance(data_url, str) or not data_url.startswith("data:") or "," not in data_url:
        raise ImageError(f"The {what} is not valid image data")
    head, b64 = data_url.split(",", 1)
    if ";base64" not in head:
        raise ImageError(f"The {what} is not valid image data")
    if len(b64) * 3 // 4 > max_bytes + 8:
        raise ImageError(f"The {what} is larger than {max_bytes // (1024 * 1024)} MB")
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise ImageError(f"The {what} is not valid image data")
    if len(raw) > max_bytes:
        raise ImageError(f"The {what} is larger than {max_bytes // (1024 * 1024)} MB")
    kind = sniff(raw)
    if kind is None:
        raise ImageError(f"The {what} must be a PNG, JPEG or WebP file")
    return raw, kind


def dimensions(raw: bytes, kind: str):
    """(width, height) from the real image data, or None if it cannot be read without Pillow."""
    if Image is not None:
        try:
            with Image.open(io.BytesIO(raw)) as im:
                size = im.size
        except Exception:
            raise ImageError("The image could not be read (is it corrupt?)")
    elif kind == "png" and len(raw) >= 24:
        size = struct.unpack(">II", raw[16:24])
    else:
        return None
    if size[0] < 1 or size[1] < 1 or size[0] * size[1] > MAX_PIXELS:
        raise ImageError("The image is too large (more than 64 megapixels)")
    return size


def make_thumbnail(src_path, dest_path) -> bool:
    """Write a JPEG thumbnail. Returns False when Pillow is unavailable."""
    if Image is None:
        return False
    with Image.open(src_path) as im:
        im.thumbnail((THUMB_PX, THUMB_PX))
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.save(dest_path, "JPEG", quality=82, optimize=True)
    return True
