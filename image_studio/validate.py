"""Turn an untrusted JSON request into a safe, fully-checked job description."""
from __future__ import annotations

import random

from . import images, workflows

MAX_PROMPT = 4000
MAX_REFS = 3
MODES = ("create", "edit", "expand")
LABELS = {"unet": "diffusion model", "clip": "text encoder", "vae": "VAE"}


class ValidationError(ValueError):
    pass


def _int(value, name, lo, hi):
    try:
        if isinstance(value, bool):
            raise ValueError
        n = int(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{name} must be a number")
    if not lo <= n <= hi:
        raise ValidationError(f"{name} must be between {lo} and {hi}")
    return n


def _clamp(value, default, lo=16, hi=16384):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _read(data_url, cfg, what):
    try:
        raw, kind = images.decode_data_url(data_url, cfg.max_upload_mb * 1024 * 1024, what)
        return raw, kind, images.dimensions(raw, kind)
    except images.ImageError as e:
        raise ValidationError(str(e))


def parse_job(body, cfg, available, defaults, magic_lora):
    """available: {"unet": [...], "clip": [...], "vae": [...]} as reported by ComfyUI."""
    if not isinstance(body, dict):
        raise ValidationError("The request must be a JSON object")
    mode = body.get("mode", "create")
    if mode not in MODES:
        raise ValidationError("Unknown mode")
    prompt = body.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValidationError("Write a prompt first")
    if len(prompt) > MAX_PROMPT:
        raise ValidationError(f"The prompt is too long (the limit is {MAX_PROMPT} characters)")
    steps = _int(body.get("steps", 12), "steps", 1, 50)
    seed = body.get("seed")
    seed = random.randint(1, 2**31 - 1) if seed in (None, "", 0) else _int(seed, "seed", 1, 2**31 - 1)

    sent = body.get("models") or {}
    if not isinstance(sent, dict):
        raise ValidationError("models must be an object")
    models = {}
    for key, label in LABELS.items():
        value = sent.get(key) or defaults.get(key)
        if not available.get(key):
            raise ValidationError(f"No {label} is installed in ComfyUI. See the setup notes in the README.")
        if not isinstance(value, str) or value not in available[key]:
            raise ValidationError(f"Unknown {label}: choose one from the list")
        models[key] = value

    magic = bool(body.get("magic"))
    if (magic or mode == "expand") and not magic_lora:
        raise ValidationError("Magic Prompt needs its LoRA file in ComfyUI/models/loras (see the README)")

    imgs = {"src": None, "mask": None, "refs": []}
    if body.get("image"):
        raw, kind, dims = _read(body["image"], cfg, "image")
        dims = dims or (_clamp(body.get("image_w"), 1024), _clamp(body.get("image_h"), 1024))
        imgs["src"] = (raw, kind, dims)
    if mode == "edit" and imgs["src"] is None:
        raise ValidationError("Choose an image to edit first")

    if imgs["src"]:
        width, height = workflows.fit(*imgs["src"][2], 1048576)     # about 1 megapixel
        refs = body.get("refs") or []
        if not isinstance(refs, list):
            raise ValidationError("refs must be a list")
        if len(refs) > MAX_REFS:
            raise ValidationError(f"You can attach up to {MAX_REFS} reference images")
        for i, r in enumerate(refs):
            if not isinstance(r, dict):
                raise ValidationError("Invalid reference image")
            raw, kind, dims = _read(r.get("data"), cfg, f"reference image {i + 2}")
            dims = dims or (_clamp(r.get("w"), 1024), _clamp(r.get("h"), 1024))
            imgs["refs"].append((raw, kind, workflows.fit(dims[0], dims[1], 589824)))
        if body.get("mask") and mode == "edit":
            raw, kind, _ = _read(body["mask"], cfg, "mask")
            imgs["mask"] = (raw, kind)
    else:
        width = _int(body.get("width", 1024), "width", 256, 2048) // 16 * 16
        height = _int(body.get("height", 1024), "height", 256, 2048) // 16 * 16

    return {"mode": mode, "prompt": prompt.strip(), "steps": steps, "seed": seed, "models": models,
            "magic": magic, "width": width, "height": height, "images": imgs}
