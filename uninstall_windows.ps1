# Remove what setup installed inside this folder (Windows), after showing what and asking.  Run through uninstall.bat.
#   -KeepModels   keep ComfyUI\models        -Images   also delete your images        -Yes   do not ask
param([switch]$KeepModels, [switch]$Images, [switch]$Yes)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = $PSScriptRoot; Set-Location $root
function Say($m) { Write-Host ""; Write-Host $m -ForegroundColor Cyan }
if (-not (Test-Path "image_studio\__main__.py")) { throw "Run this from the Private Image Studio folder." }
$port = if ($env:IMAGE_STUDIO_PORT) { $env:IMAGE_STUDIO_PORT } else { "7860" }
try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$port/healthz" | Out-Null; throw "RUNNING" } catch { if ($_.Exception.Message -eq "RUNNING") { throw "Private Image Studio seems to be running. Close it first, then run this again." } }
function Size($p) { $b = (Get-ChildItem -Recurse -Force $p -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum; if ($b -ge 1GB) { "{0:N1} GB" -f ($b / 1GB) } else { "{0:N0} MB" -f ($b / 1MB) } }
$out = if ($env:IMAGE_STUDIO_OUTPUT) { $env:IMAGE_STUDIO_OUTPUT } else { Join-Path $env:USERPROFILE "Pictures\PrivateImageStudio" }   # the same default folder the app uses
$task = Get-ScheduledTask -TaskName "Private Image Studio" -ErrorAction SilentlyContinue
Say "This will remove, inside ${root}:"
foreach ($d in "venv", ".tools") { if (Test-Path $d) { "  {0,-20} {1}" -f $d, (Size $d) } }
if (Test-Path "ComfyUI") { "  {0,-20} {1} {2}" -f "ComfyUI", (Size "ComfyUI"), $(if ($KeepModels) { "(without ComfyUI\models)" } else { "(includes the model files)" }) }
if ($task) { "  start-at-login task" }
if ($Images) { if ((Test-Path $out) -and $out.Length -gt 8) { "  {0}  {1}  <- your images" -f $out, (Size $out) } else { $Images = $false; "  (no images folder found at $out)" } }
elseif (Test-Path $out) { "  Your images in $out are kept." }
if (-not $Yes) { $ans = Read-Host "Type yes to continue"; if ($ans -ne "yes") { Write-Host "Cancelled. Nothing was removed."; return } }
if ($task) { Unregister-ScheduledTask -TaskName "Private Image Studio" -Confirm:$false }
foreach ($i in "venv", ".tools", ".setup-complete", ".cpu-mode", "studio.log", "comfyui.log") { if (Test-Path $i) { Remove-Item -Recurse -Force $i } }
if (Test-Path "ComfyUI") {
  if ($KeepModels) { Get-ChildItem -Force "ComfyUI" | Where-Object { $_.Name -ne "models" } | Remove-Item -Recurse -Force } else { Remove-Item -Recurse -Force "ComfyUI" }
}
if ($Images) { Remove-Item -Recurse -Force $out }
Say "Removed."
Write-Host "The project folder itself is still here ($root). To finish, delete it."
