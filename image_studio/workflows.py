"""ComfyUI graph builders. Pure functions: no network, easy to test."""
import math


def fit(iw, ih, max_px):
    """Scale (iw, ih) down to at most max_px pixels, keep the aspect ratio, multiples of 16."""
    iw, ih = max(1, int(iw)), max(1, int(ih))
    scale = min(1.0, math.sqrt(max_px / (iw * ih)))
    return max(256, int(iw * scale) // 16 * 16), max(256, int(ih * scale) // 16 * 16)


def scheduler_inputs(required, steps, w, h):
    s = {"steps": steps, "mu": 1.25, "std": 2.25, "alpha": 0.25}
    if "model" in required:
        s["model"] = ["1", 0]
    if "width" in required:
        s["width"] = w
    if "height" in required:
        s["height"] = h
    return s


def _loaders(m):
    return {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": m["unet"]}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": m["clip"], "type": "ideogram4", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": m["vae"]}},
    }


def _magic(wf, prompt, seed, w, h, lora, max_tokens, ref=None, extra=()):
    wf["30"] = {"class_type": "LoraLoader", "inputs": {
        "model": ["1", 0], "clip": ["2", 0], "lora_name": lora, "strength_model": 0.0, "strength_clip": 1.0}}
    inputs = {"clip": ["30", 1], "prompt": prompt, "seed": seed, "max_length": max_tokens,
              "temperature": 0.7, "top_k": 20, "top_p": 0.8}
    if ref:
        inputs["images.image1"] = ref
        for i, r in enumerate(extra, start=2):
            inputs[f"images.image{i}"] = r
    else:
        inputs["width"], inputs["height"] = w, h
    wf["31"] = {"class_type": "Ideogram46MagicPrompt", "inputs": inputs}
    wf["32"] = {"class_type": "PreviewAny", "inputs": {"source": ["31", 0]}}
    return ["31", 0]


def build(p, names, sched, lora=None, magic_tokens=2048):
    """p: validated request. names: uploaded ComfyUI image names:
       {"src": str|None, "mask": str|None, "refs": [(name, w, h), ...]}.
       sched: required-input dict of Ideogram4Scheduler, as returned by ComfyUI."""
    mode = p["mode"]
    w, h, steps, seed, text = p["width"], p["height"], p["steps"], p["seed"], p["prompt"]
    edit = names.get("src") is not None and mode in ("edit", "expand")
    wf = _loaders(p["models"])
    if edit:
        wf["4"] = {"class_type": "LoadImage", "inputs": {"image": names["src"]}}
        wf["20"] = {"class_type": "ImageScale", "inputs": {"image": ["4", 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "disabled"}}
    refs = names.get("refs", []) if edit else []
    ref_latents, ref_scaled = [], []
    for i, (rname, rw, rh) in enumerate(refs):
        n = 50 + i * 4
        wf[str(n)] = {"class_type": "LoadImage", "inputs": {"image": rname}}
        wf[str(n + 1)] = {"class_type": "ImageScale", "inputs": {"image": [str(n), 0], "upscale_method": "lanczos", "width": rw, "height": rh, "crop": "disabled"}}
        wf[str(n + 2)] = {"class_type": "VAEEncode", "inputs": {"pixels": [str(n + 1), 0], "vae": ["3", 0]}}
        ref_latents.append([str(n + 2), 0])
        ref_scaled.append([str(n + 1), 0])

    caption = text
    if p.get("magic") or mode == "expand":
        caption = _magic(wf, text, seed, w, h, lora, magic_tokens, ref=["20", 0] if edit else None, extra=ref_scaled)
    if mode == "expand":
        return wf

    tail = {
        "8": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
    }
    if not edit:
        wf.update({
            "4": {"class_type": "CLIPTextEncode", "inputs": {"text": caption, "clip": ["2", 0]}},
            "5": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
            "6": {"class_type": "Ideogram4Scheduler", "inputs": scheduler_inputs(sched, steps, w, h)},
            "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
            "9": {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": ["4", 0]}},
            "10": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["8", 0], "guider": ["9", 0], "sampler": ["7", 0], "sigmas": ["6", 0], "latent_image": ["5", 0]}},
            "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
            "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": "PrivateImageStudio"}},
        })
        wf.update(tail)
        return wf

    snap = {"image": ["14", 0], "reference": ["20", 0], "change_threshold": 15.0, "blur": 8.0, "feather": 60.0, "shade_match": True}
    final = ["15", 0]
    if names.get("mask"):
        wf["40"] = {"class_type": "LoadImage", "inputs": {"image": names["mask"]}}
        wf["41"] = {"class_type": "ImageScale", "inputs": {"image": ["40", 0], "upscale_method": "bilinear", "width": w, "height": h, "crop": "disabled"}}
        wf["42"] = {"class_type": "ImageToMask", "inputs": {"image": ["41", 0], "channel": "red"}}
        snap["mask"] = ["42", 0]
        # Only the painted area may change: everything outside is restored from the original.
        wf["17"] = {"class_type": "ImageCompositeMasked", "inputs": {
            "destination": ["20", 0], "source": ["15", 0], "x": 0, "y": 0, "resize_source": False, "mask": ["42", 0]}}
        final = ["17", 0]
    wf.update({
        "5": {"class_type": "VAEEncode", "inputs": {"pixels": ["20", 0], "vae": ["3", 0]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": caption, "clip": ["2", 0]}},
        "7": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["6", 0], "latent": ["5", 0]}},
        "9": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "10": {"class_type": "Ideogram4Scheduler", "inputs": scheduler_inputs(sched, steps, w, h)},
        "11": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "13": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["8", 0], "guider": ["12", 0], "sampler": ["9", 0], "sigmas": ["10", 0], "latent_image": ["11", 0]}},
        "14": {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["3", 0]}},
        "15": {"class_type": "Ideogram46Snapback", "inputs": snap},
        "16": {"class_type": "SaveImage", "inputs": {"images": final, "filename_prefix": "PrivateImageStudioEdit"}},
    })
    wf.update(tail)
    cond = ["7", 0]
    for i, lat in enumerate(ref_latents):
        rid = str(53 + i * 4)
        wf[rid] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": cond, "latent": lat}}
        cond = [rid, 0]
    wf["12"] = {"class_type": "BasicGuider", "inputs": {"model": ["1", 0], "conditioning": cond}}
    return wf
