# First-run setup for Windows. Installs everything INSIDE this folder.
#   powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1 [options]
# Options:
#   -SkipModels          install the backend only
#   -ModelsFrom <dir>    use model files that already exist in <dir> (the .gguf and the text encoder), without copying them
#   -WithLora            also download the experimental Magic Prompt LoRA (0.84 GB)
#   -Cpu / -Cuda         force CPU or NVIDIA GPU mode (default: NVIDIA GPU if one is found, otherwise CPU)
# Safe to run again: it only does what is still missing.
param([switch]$SkipModels, [switch]$WithLora, [switch]$Cpu, [switch]$Cuda, [string]$ModelsFrom = "")
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root
function Say($m) { Write-Host ""; Write-Host $m -ForegroundColor Cyan }
$ComfyUrl = "https://github.com/comfyanonymous/ComfyUI";  $ComfySha = "c21722a1c0b596629d055ac5f55490f42859ecdb"
$GgufUrl  = "https://github.com/molbal/ComfyUI-GGUF";     $GgufSha  = "81f36548bbe866dbf30053ff8fac6f8a49ccaa2c"
if ($root -match "OneDrive") { Write-Warning "This folder is inside OneDrive. OneDrive will try to sync gigabytes of model files; a folder outside it (for example C:\PrivateImageStudio) is better." }

New-Item -ItemType Directory -Force -Path ".tools" | Out-Null
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root ".tools\python"
$env:UV_CACHE_DIR = Join-Path $root ".tools\cache"

# ---- which device?
$nv = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object { $_.Name -match "NVIDIA" })
if ($Cuda) { $mode = "cuda" } elseif ($Cpu) { $mode = "cpu" } elseif ($nv.Count -gt 0) { $mode = "cuda" } else { $mode = "cpu" }
if ($mode -eq "cpu") {
  Write-Host "No NVIDIA GPU found (or -Cpu given): using the CPU. It works but is slow, many minutes per image." -ForegroundColor Yellow
  "cpu" | Out-File -Encoding ascii ".cpu-mode"
} else {
  if (Test-Path ".cpu-mode") { Remove-Item ".cpu-mode" }
  Write-Host ("NVIDIA GPU found: " + $nv[0].Name)
}

Say "1/5  Python tools"
$uvCmd = Get-Command uv -ErrorAction SilentlyContinue
if ($uvCmd) { $uv = $uvCmd.Source }
elseif (Test-Path ".tools\uv.exe") { $uv = Join-Path $root ".tools\uv.exe" }
else {
  Write-Host "Downloading the uv installer from astral.sh..."
  Invoke-WebRequest -UseBasicParsing https://astral.sh/uv/install.ps1 -OutFile ".tools\uv-install.ps1"
  $env:UV_UNMANAGED_INSTALL = Join-Path $root ".tools"
  $env:UV_NO_MODIFY_PATH = "1"
  & powershell -NoProfile -ExecutionPolicy Bypass -File ".tools\uv-install.ps1" | Out-Null
  $uv = Join-Path $root ".tools\uv.exe"
}
if (-not (Test-Path $uv)) { throw "Could not install uv." }

Say "2/5  ComfyUI and the GGUF node (pinned, tested versions)"
$hasGit = [bool](Get-Command git -ErrorAction SilentlyContinue)
function Fetch($url, $sha, $dest) {
  if ((Test-Path (Join-Path $dest ".git")) -and $hasGit) {
    if ((git -C $dest rev-parse HEAD 2>$null) -eq $sha) { Write-Host "  $dest already there"; return }
    Write-Host "  updating $dest to the tested version"
    git -C $dest fetch -q --depth 1 "$url.git" $sha; git -C $dest checkout -q -f FETCH_HEAD
    if ($LASTEXITCODE -ne 0) { throw "Could not update $dest. Check the internet connection." }
    return
  }
  if ((Test-Path (Join-Path $dest ".git")) -or (Test-Path (Join-Path $dest ".fetched-$sha"))) { Write-Host "  $dest already there"; return }
  $keep = $null
  if (Test-Path (Join-Path $dest "models")) { $keep = Join-Path $root ".tools\models-keep"; if (Test-Path $keep) { Remove-Item -Recurse -Force $keep }; Move-Item (Join-Path $dest "models") $keep }
  if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
  if ($hasGit) {
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    git -C $dest init -q; git -C $dest fetch -q --depth 1 "$url.git" $sha; git -C $dest checkout -q FETCH_HEAD
  } else {
    Write-Host "  git not installed: downloading $dest as a zip instead"
    $zip = Join-Path $root ".tools\dl.zip"; $tmp = Join-Path $root ".tools\unzip"
    Invoke-WebRequest -UseBasicParsing "$url/archive/$sha.zip" -OutFile $zip
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $parent = Split-Path $dest -Parent
    if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    Move-Item (Get-ChildItem $tmp | Select-Object -First 1).FullName $dest
    Remove-Item -Force $zip; Remove-Item -Recurse -Force $tmp
    "" | Out-File -Encoding ascii (Join-Path $dest ".fetched-$sha")
  }
  if ($keep) { $m = Join-Path $dest "models"; if (Test-Path $m) { Get-ChildItem -Force $m | ForEach-Object { if (-not (Test-Path (Join-Path $keep $_.Name))) { Move-Item $_.FullName $keep } }; Remove-Item -Recurse -Force $m }; Move-Item $keep $m }
}
Fetch $ComfyUrl $ComfySha "ComfyUI"
Fetch $GgufUrl $GgufSha "ComfyUI\custom_nodes\ComfyUI-GGUF"

Say "3/5  Python 3.12 environment ($mode build of PyTorch)"
$py = Join-Path $root "venv\Scripts\python.exe"
$ok = $false
if (Test-Path $py) { & $py -c "import aiohttp, torch, gguf" 2>$null; $ok = ($LASTEXITCODE -eq 0) }
if ($ok) { Write-Host "  already installed" } else {
  if (Test-Path "venv") { Remove-Item -Recurse -Force "venv" }
  & $uv venv --python 3.12 venv
  if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment." }
  if ($mode -eq "cuda") {
    # cu128 matches current NVIDIA drivers; change the index if pytorch.org recommends another for your card
    & $uv pip install --python $py torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
  } else {
    & $uv pip install --python $py torch torchvision torchaudio   # the PyPI build for Windows is already CPU-only
  }
  if ($LASTEXITCODE -ne 0) { throw "PyTorch install failed." }
  & $uv pip install --python $py -r ComfyUI\requirements.txt "gguf>=0.19" aiohttp pillow
  if ($LASTEXITCODE -ne 0) { throw "Installing the ComfyUI requirements failed." }
}
if (Test-Path ".tools\cache") { Remove-Item -Recurse -Force ".tools\cache" }

Say "4/5  Model files"
$m = "ComfyUI\models"
foreach ($d in "unet","text_encoders","vae","loras") { New-Item -ItemType Directory -Force -Path "$m\$d" | Out-Null }
if ($ModelsFrom) {
  $src = (Resolve-Path $ModelsFrom).Path -replace "\\", "/"
  $yaml = "studio_models:`n  base_path: `"$src`"`n  unet: ./`n  text_encoders: ./`n"
  if (Test-Path (Join-Path $ModelsFrom "flux2-vae.safetensors")) { $yaml += "  vae: ./`n" }
  [IO.File]::WriteAllText((Join-Path $root "ComfyUI\extra_model_paths.yaml"), $yaml)
  Write-Host "  using model files in place from $ModelsFrom (nothing is copied)"
}
function Have($rel) { (Test-Path "$m\$rel") -or ($ModelsFrom -and (Test-Path (Join-Path $ModelsFrom (Split-Path $rel -Leaf)))) }
$have = (Have "unet\Ideogram-4.6-dev-Q4_K_M.gguf") -and (Have "text_encoders\qwen3vl_8b_int8_convrot.safetensors") -and (Have "vae\flux2-vae.safetensors")
if ($have) { Write-Host "  all three model files are present" }
elseif ($SkipModels) { Write-Host "  skipped (put the files in $m\unet, text_encoders and vae, or run this again later)" }
else {
  $tokenFile = Join-Path $env:USERPROFILE ".cache\huggingface\token"
  if (-not $env:HF_TOKEN -and -not (Test-Path $tokenFile)) {
    Write-Host "  The model files are gated on Hugging Face. Before continuing:"
    Write-Host "    1. Sign in at https://huggingface.co and accept the licence on BOTH pages:"
    Write-Host "         https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy"
    Write-Host "         https://huggingface.co/Abiray/Ideogram-4.6-dev-GGUF"
    Write-Host "    2. Create a READ token at https://huggingface.co/settings/tokens"
    Write-Host "  The token is used for this run only and is not saved. Press Enter to skip for now."
    $sec = Read-Host "  Hugging Face token" -AsSecureString
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
    if ($plain) { $env:HF_TOKEN = $plain }
  }
  if ($env:HF_TOKEN -or (Test-Path $tokenFile)) {
    $extra = @(); if ($WithLora) { $extra += "--with-lora" }
    & $py tools\download_models.py --root $root @extra
    if ($LASTEXITCODE -ne 0) { throw "Model download failed. Run this again to resume." }
  } else { Write-Host "  skipped. Run this again when you have a token." }
}

Say "5/5  Done"
Get-Date | Out-File ".setup-complete"
Write-Host "Setup finished ($mode mode). Start the app by double-clicking start.bat."
