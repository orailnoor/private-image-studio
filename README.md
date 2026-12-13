# Private Image Studio

Run the **Ideogram 4.6 dev** image model on your own computer, with a clean browser UI.
Create images from text, edit them with a brush mask, and combine them with reference images. Nothing leaves your machine.

> Unofficial community project, not affiliated with Ideogram. The model files are **not** included: you download them
> yourself after accepting Ideogram's licence (see [Licence](#licence)).

* **Create**: text to image. The model is very good at lettering, so put the words you want drawn in quotes.
* **Edit**: change an image with an instruction. Paint a **mask** and only that area can change; everything outside it is restored from the original, pixel for pixel.
* **Reference images** (up to 3): "replace the phone's screen with the second image".
* **Live progress and a reliable Stop button**, a persistent gallery, light and dark mode, an honest time estimate.
* One self-contained folder: nothing is installed anywhere else, and deleting the folder removes everything.

## Install

### The quickest way: one command

| | |
|---|---|
| macOS / Linux | `curl -fsSL https://raw.githubusercontent.com/orailnoor/private-image-studio/main/install.sh \| bash` |
| Windows (PowerShell) | `irm https://raw.githubusercontent.com/orailnoor/private-image-studio/main/install.ps1 \| iex` |

It downloads the project (into `~/private-image-studio`, or `C:\PrivateImageStudio` on Windows) and runs the setup for you.
You can read [`install.sh`](install.sh) or [`install.ps1`](install.ps1) first: they only clone this repository and start the setup.
Run the same command again later to update.

### Or in three steps

**1. Get it**

```bash
git clone https://github.com/orailnoor/private-image-studio.git
cd private-image-studio
```

**2. Set up** (once, about 20 to 40 minutes, mostly the 16 GB model download)

| | |
|---|---|
| macOS / Linux | `./setup.sh` |
| Windows | double-click `setup.bat` |

It installs Python and ComfyUI **inside this folder** and downloads the model files. You need a free Hugging Face
account for the download: accept the licence on [both model pages](#get-the-model-files), create a *read* token, and paste it when
asked (it is used for that run only and is never saved). Setup can be run again at any time; it only does what is missing
and resumes interrupted downloads. If you press Enter without a token, setup still finishes, and the app shows a
**download screen** where you can paste the token later (see below).

**3. Launch**

| | |
|---|---|
| macOS | double-click **`Start Private Image Studio.command`** (first time: right-click, Open), or `./start.sh` |
| Linux | `./start.sh` |
| Windows | double-click `start.bat` |

Your browser opens <http://127.0.0.1:7860>. The terminal window **is** the app: close it, or press Ctrl+C, to stop.
If you launch before running setup, the launcher runs setup for you.

## What you need

| Your machine | What to expect |
|---|---|
| **Apple Silicon Mac, 16 GB+ memory** | Tested on an M5 Pro with 24 GB: about 40 s for 768x768 at 6 steps, about 2 min for 1024x1024 at 12 steps. |
| **Windows or Linux with an NVIDIA GPU (8 GB+ VRAM)** | Setup installs the CUDA build of PyTorch. Ran on Linux with a 24 GB cloud GPU (NVIDIA L4 / A10G): about 45 s per image at 1024x1024 and 20 steps. *Windows with an NVIDIA GPU has not been tested yet.* |
| **No usable GPU (CPU only)** | Works but is very slow: tested on a Windows laptop CPU, about 5 minutes per step at 512x512 (around 20 minutes for one small image). Setup detects this and the app warns you. Use 512x512 and 6 to 8 steps, and leave it running. |

Also: about **25 GB of free disk**, an internet connection for setup, and `git` (on a Mac: `xcode-select --install`).
On Windows `git` and Python are not required.

## Get the model files

Setup downloads these (about 16 GB). To fetch them yourself, accept the licence on **both** pages first:

1. <https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy>
2. <https://huggingface.co/Abiray/Ideogram-4.6-dev-GGUF>

| File | Size | Goes in |
|---|---|---|
| `Ideogram-4.6-dev-Q4_K_M.gguf` | 6.2 GB | `ComfyUI/models/unet/` |
| `qwen3vl_8b_int8_convrot.safetensors` | 9.4 GB | `ComfyUI/models/text_encoders/` |
| `flux2-vae.safetensors` | 0.3 GB | `ComfyUI/models/vae/` |

You can also do this **inside the app**: if the model files are missing, the page shows a "Download the model files here"
card with the two licence links, a box for your token (it is used for this download only and is never saved or shown again), a licence
checkbox, and a progress bar for each file. A download that is interrupted continues where it stopped. The terminal setup and the app
use the same downloader.

Create a read token at <https://huggingface.co/settings/tokens>. Downloads are checked against Hugging Face's
SHA-256 checksums. Already have the files? macOS/Linux: copy them into the folders above. Windows:
`setup.bat -ModelsFrom "D:\path\to\folder"` uses them in place.

## Tips for good results

* Put any text you want in the picture **in quotes**: `a chalkboard that says "OPEN LATE"`.
* **Edit** works best with a specific instruction: say *where* the change goes and *describe* what is in a reference image. A vague "fit the image in the screen" often changes nothing.
* Paint a mask over the part you want changed to keep everything else exactly as it was.
* The first image is slower because the models load. Later ones are faster.
* **Magic Prompt** (rewrites a short prompt into a long caption) is experimental and very slow without an NVIDIA GPU. It is off by default.

## Update and uninstall

| | macOS / Linux | Windows |
|---|---|---|
| **Update** to the latest version (close the app first) | `./update.sh` | double-click `update.bat` |
| **Uninstall** what setup installed (asks first) | `./uninstall.sh` | double-click `uninstall.bat` |

Updating keeps your images and model files. `./update.sh` needs a copy that was installed with git (the clone or the one-line
install). Uninstalling shows what it will remove and its size, and keeps your images unless you add `--images` (`-Images` on
Windows). Add `--keep-models` (`-KeepModels`) to keep the 16 GB of model files for a later reinstall. Afterwards the project
folder itself is still there: delete it to finish. The Windows update and uninstall scripts have not been tested on real hardware yet.

## Troubleshooting

| You see | Do this |
|---|---|
| A setup card instead of the editor | The model files or a component are missing. Run `./setup.sh` (or `setup.bat`), then click **Check again**. |
| "ComfyUI did not start" | Open `comfyui.log` in this folder. Most often a component is missing: run setup again. |
| "step 12/2048" and it takes forever | That is Magic Prompt writing a caption, not image steps. Press Stop and turn Magic Prompt off. |
| It is slow | Check the chip at the top left: it shows what is computing (Apple GPU, NVIDIA GPU or CPU). CPU is very slow. |
| Port 7860 is in use | `./start.sh --port 7861` |
| Setup stopped half way | Run it again. It continues where it stopped. |
| The download card says Hugging Face refused | The token must be a *read* token, and you must click Agree on **both** model pages (links on the card). |
| "Not enough free disk space" | The three files need about 17 GB free. Free some space and press Download again; finished files are kept. |
| Moved the folder and it will not start | Just launch again: it rebuilds the environment (about 10 minutes; the models are kept). |

## Using it from another computer

By default only this computer can reach it. The safest way to use it from another machine is an SSH tunnel:

```bash
ssh -N -L 7860:127.0.0.1:7860 you@the-machine      # then browse http://127.0.0.1:7860
```

To listen on your network you **must** set a password (the server refuses to start without one):

```bash
IMAGE_STUDIO_TOKEN='a long passphrase' ./start.sh --host 0.0.0.0
```

There is no HTTPS: on an untrusted network put it behind a reverse proxy that terminates TLS and add the public name with `--allow-host`.

## Options

Add them after the launcher name, e.g. `./start.sh --port 8000`.

| Option | Env var | Default | |
|---|---|---|---|
| `--port` / `--host` | `IMAGE_STUDIO_PORT` / `_HOST` | `7860` / `127.0.0.1` | a non-loopback host needs `--token` |
| `--token` | `IMAGE_STUDIO_TOKEN` | none | password for the UI and API |
| `--output PATH` | `IMAGE_STUDIO_OUTPUT` | `~/Pictures/PrivateImageStudio` | gallery folder (PNG plus a `.json` with the settings) |
| `--root PATH` | `IMAGE_STUDIO_ROOT` | this folder | folder containing `ComfyUI/` and `venv/` |
| `--cpu` | `IMAGE_STUDIO_CPU` | auto | force CPU mode |
| `--comfy-port` | `IMAGE_STUDIO_COMFY_PORT` | `8188` | |
| `--max-queue N` | `IMAGE_STUDIO_MAX_QUEUE` | `5` | jobs waiting or running; more get HTTP 429 |
| `--max-upload-mb N` | `IMAGE_STUDIO_MAX_UPLOAD_MB` | `25` | per uploaded image |
| `--keep-days N` | `IMAGE_STUDIO_KEEP_DAYS` | `0` (forever) | delete gallery images older than N days |
| `--magic-tokens N` | `IMAGE_STUDIO_MAGIC_TOKENS` | `2048` | cap on Magic Prompt caption length |
| `--stop-grace S` | `IMAGE_STUDIO_STOP_GRACE` | `15` | seconds to wait for Stop before restarting ComfyUI |
| `--allow-host NAME` | | | extra `Host` name to accept (reverse proxy) |
| `--log-file PATH` | `IMAGE_STUDIO_LOG_FILE` | stderr | rotating log |
| `--no-backend` / `--no-browser` | | | do not start ComfyUI / do not open a tab |

If ComfyUI is already listening on port 8188 it is reused (and never stopped); otherwise one is started and stopped
again when you quit. A ComfyUI that this program started and that crashes is restarted (up to 5 times in 10 minutes).
**Stop** asks ComfyUI to interrupt and waits for confirmation; if ComfyUI does not react it is restarted, so a stuck job
can never block the queue.

### Already have ComfyUI somewhere else?

Point `--root` at the folder that contains `ComfyUI/` and `venv/`. Requirements there: ComfyUI 0.48.0+, the
[ComfyUI-GGUF](https://github.com/molbal/ComfyUI-GGUF) node, and the three model files above (optionally
`loras/qwen3vl_8b_ideogram_4.6_magic_prompt_lora_bf16.safetensors` for Magic Prompt).

### Run it at login

macOS: `./deploy/install_launchd.sh` (`--uninstall` removes it). Linux: `deploy/private-image-studio.service` (systemd user unit, instructions inside).
Windows: `deploy\install_windows_task.ps1` *(untested)*. Run the first launch once so setup is done. Health check: `GET /healthz`.

## Security

* A password is required unless the server is loopback-only; 8 wrong passwords lock that address out for 5 minutes.
* Cross-site requests are refused (same-origin check, `SameSite=Strict` cookie, `Host` allow-list against DNS rebinding).
* Strict Content-Security-Policy, and everything from the server is inserted into the page as text, never HTML.
* Every request is validated (sizes, counts, model names against ComfyUI's own lists, image headers and pixel limits, upload size). Image names are checked so nothing outside the gallery is reachable.
* One generation at a time, a bounded queue, a 30 minute job timeout, and temporary files are cleaned up.

Not covered: TLS, per-user accounts, and anything else running as the same user.

## HTTP API

JSON, same password as the UI.

| | |
|---|---|
| `GET /api/status` | backend state, device, warnings, models, queue, limits |
| `POST /api/jobs` | `{mode: create\|edit\|expand, prompt, steps, seed, width, height, models, magic, image, mask, refs}` (images are `data:image/...;base64,...`). Returns `202 {id, seed, ahead}` |
| `GET /api/jobs`, `GET /api/jobs/{id}` | active jobs, or one job (`state`, `step`, `max`, `unit`, `image`) |
| `POST /api/jobs/{id}/cancel` | stops that job only |
| `GET /api/history?limit=40&before=<name>` | gallery page, newest first |
| `GET /images/{name}`, `GET /thumbs/{name}`, `DELETE /api/history/{name}` | |

## Development

```bash
python -m unittest discover -s tests -t .     # 51 tests, ~20 s, no GPU or models needed
```

The tests run the real app against a fake ComfyUI. To try the UI without any model files:

```bash
python -m tests.run_fake_comfy --port 8199 --delay 6 &
python -m image_studio --no-backend --comfy-port 8199 --port 7899 --root /tmp/fake-studio --no-browser
```

(`--no-models` on the fake shows the setup screen, `--cpu` makes it report a CPU.) The tests do not judge image quality; that was checked by hand.

## Licence

The code in this repository is under the [MIT licence](LICENSE).

The **model is not**. Ideogram 4.6 is released under the Ideogram 4.6 Non-Commercial licence: free for personal use and
for businesses with less than US$1M total annual revenue; offering it to others as a hosted service or API needs a
separate agreement with Ideogram. Read it on the Hugging Face pages above before you use it.
