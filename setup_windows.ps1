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
$ProgressPreference = "SilentlyContinue"   # the progress bar makes downloads many times slower in Windows PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$root = $PSScriptRoot
Set-Location $root
function Say($m) { Write-Host ""; Write-Host $m -ForegroundColor Cyan }
# Run a native program quietly and return its exit code. Windows PowerShell 5.1 turns redirected stderr into an error
# that stops the script when $ErrorActionPreference is "Stop", so it is relaxed just for this call.
function Quiet([scriptblock]$cmd) { $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"; try { & $cmd 2>&1 | Out-Null; return $LASTEXITCODE } finally { $ErrorActionPreference = $old } }
function Output([scriptblock]$cmd) { $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"; try { return (& $cmd 2>$null) } finally { $ErrorActionPreference = $old } }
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
} else {
  $gpuName = if ($nv.Count -gt 0) { $nv[0].Name } else { "(not detected, -Cuda given)" }
  Write-Host ("NVIDIA GPU: " + $gpuName)
  $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
  if ($smi) {
    $info = Output { nvidia-smi --query-gpu=driver_version,memory.total --format=csv,noheader }
    if ($info) { Write-Host ("  driver, video memory: " + (@($info)[0])) }
  } else {
    Write-Warning "nvidia-smi was not found, so the NVIDIA driver may be missing or very old. If setup falls back to the CPU, install the latest driver from nvidia.com and run setup again."
  }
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
    if ((Output { git -C $dest rev-parse HEAD }) -eq $sha) { Write-Host "  $dest already there"; return }
    Write-Host "  updating $dest to the tested version"
    $rc = Quiet { git -C $dest fetch -q --depth 1 "$url.git" $sha }; if ($rc -eq 0) { $rc = Quiet { git -C $dest checkout -q -f FETCH_HEAD } }
    if ($rc -ne 0) { throw "Could not update $dest. Check the internet connection." }
    return
  }
  if ((Test-Path (Join-Path $dest ".git")) -or (Test-Path (Join-Path $dest ".fetched-$sha"))) { Write-Host "  $dest already there"; return }
  $keep = $null
  if (Test-Path (Join-Path $dest "models")) { $keep = Join-Path $root ".tools\models-keep"; if (Test-Path $keep) { Remove-Item -Recurse -Force $keep }; Move-Item (Join-Path $dest "models") $keep }
  if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
  if ($hasGit) {
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $rc = Quiet { git -C $dest init -q }; if ($rc -eq 0) { $rc = Quiet { git -C $dest fetch -q --depth 1 "$url.git" $sha } }; if ($rc -eq 0) { $rc = Quiet { git -C $dest checkout -q FETCH_HEAD } }
    if ($rc -ne 0) { throw "Could not download $url. Check the internet connection and run setup again." }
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
# prints the GPU name and exits 0 only if PyTorch can really run a calculation on the NVIDIA card
$gpuTest = "import torch,sys; ok=torch.cuda.is_available(); x=(torch.ones(2,device='cuda')*2).sum().item() if ok else 0; print(torch.cuda.get_device_name(0) if ok else 'none'); sys.exit(0 if x==4 else 1)"
function GpuWorks { (Quiet { & $py -c $gpuTest }) -eq 0 }
function InstallTorch($index) {
  # uv output goes to the screen (Out-Host) so the only thing this function returns is $true or $false
  if ($index) { & $uv pip install --python $py --reinstall-package torch --reinstall-package torchvision --reinstall-package torchaudio torch torchvision torchaudio --index-url "https://download.pytorch.org/whl/$index" | Out-Host }
  else { & $uv pip install --python $py --reinstall-package torch --reinstall-package torchvision --reinstall-package torchaudio torch torchvision torchaudio | Out-Host }   # the PyPI build for Windows is CPU-only
  return ($LASTEXITCODE -eq 0)
}
$ok = (Test-Path $py) -and ((Quiet { & $py -c "import aiohttp, torch, gguf" }) -eq 0)
if (-not $ok) {
  if (Test-Path "venv") { Remove-Item -Recurse -Force "venv" }
  & $uv venv --python 3.12 venv
  if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment." }
}
if ($mode -eq "cuda" -and -not ($ok -and (GpuWorks))) {
  # cu128 needs a recent driver (R570+) and covers RTX 20xx and newer; cu126 also covers older cards (GTX 10xx) and drivers
  $works = $false
  foreach ($index in "cu128", "cu126") {
    Write-Host "  installing the CUDA build of PyTorch ($index)..."
    if ((InstallTorch $index) -and (GpuWorks)) { $works = $true; break }
    Write-Host "  the $index build cannot use this graphics card" -ForegroundColor Yellow
  }
  if (-not $works) {
    Write-Warning "PyTorch could not use the NVIDIA card (driver too old, or the card is not supported). Falling back to the CPU, which is slow. Updating the NVIDIA driver and running setup again may fix this."
    $mode = "cpu"
    if (-not (InstallTorch $null)) { throw "PyTorch install failed." }
  }
} elseif (-not $ok) {
  if (-not (InstallTorch $null)) { throw "PyTorch install failed." }
}
if ($mode -eq "cuda") { Write-Host ("  GPU check passed: " + (@(Output { & $py -c $gpuTest }))[0]) }
if ($mode -eq "cpu") { "cpu" | Out-File -Encoding ascii ".cpu-mode" } elseif (Test-Path ".cpu-mode") { Remove-Item -Force ".cpu-mode" }
if (-not $ok) {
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
$freeGB = [math]::Floor((Get-PSDrive -Name ((Get-Item $root).PSDrive.Name)).Free / 1GB)
$have = (Have "unet\Ideogram-4.6-dev-Q4_K_M.gguf") -and (Have "text_encoders\qwen3vl_8b_int8_convrot.safetensors") -and (Have "vae\flux2-vae.safetensors")
if ($have) { Write-Host "  all three model files are present" }
elseif ($SkipModels) { Write-Host "  skipped (put the files in $m\unet, text_encoders and vae, or run this again later)" }
else {
  if ($freeGB -lt 20) { Write-Warning "Only $freeGB GB free on this drive; the model files need about 17 GB." }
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
