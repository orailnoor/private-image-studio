# Update Private Image Studio (Windows).  Run through update.bat.
# Downloads the newest code, moves ComfyUI to the tested version, refreshes packages. Images and model files are not touched.
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = $PSScriptRoot; Set-Location $root
function Say($m) { Write-Host ""; Write-Host $m -ForegroundColor Cyan }
if (-not (Test-Path "image_studio\__main__.py")) { throw "Run this from the Private Image Studio folder." }
if (-not (Test-Path ".git")) { throw "This copy was not installed with git, so it cannot update itself. Run install.ps1 again into a new folder (model files can be moved over: ComfyUI\models)." }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw "git is required." }
$port = if ($env:IMAGE_STUDIO_PORT) { $env:IMAGE_STUDIO_PORT } else { "7860" }
try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "http://127.0.0.1:$port/healthz" | Out-Null; throw "RUNNING" } catch { if ($_.Exception.Message -eq "RUNNING") { throw "Private Image Studio seems to be running. Close it, then run update.bat again." } }
Say "Checking for a new version"
$before = git rev-parse HEAD
git pull --ff-only --quiet
if ($LASTEXITCODE -ne 0) { throw "Could not update automatically: no internet connection, or this folder has local changes ('git status' shows them)." }
$after = git rev-parse HEAD
if ($before -eq $after) { Write-Host "The code is already the latest version." }
else { Write-Host "Updated. What is new:"; git --no-pager log --format="  - %s" "$before..$after" | Select-Object -First 15 }
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "setup_windows.ps1") -SkipModels
if ($LASTEXITCODE -ne 0) { throw "Setup did not finish. Fix the problem shown above and run update.bat again." }
Say "Update finished. Start the app again with start.bat"
