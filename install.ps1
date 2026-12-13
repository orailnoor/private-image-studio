# One-line installer for Windows (PowerShell):
#   irm https://raw.githubusercontent.com/orailnoor/private-image-studio/main/install.ps1 | iex
# It downloads this project into C:\PrivateImageStudio (or the folder you choose) and runs setup_windows.ps1 there.
# Safe to run again: an existing install is updated, then setup finishes whatever is missing.
# You can read this file first; everything it does is shown below. Nothing is installed outside the project folder.
# Options (set before running, for example:  $env:PIS_DIR = "D:\studio"):
#   PIS_DIR       where to install          (default: C:\PrivateImageStudio, outside OneDrive on purpose)
#   PIS_REPO      the GitHub project        (default: orailnoor/private-image-studio)
#   PIS_REF       branch or tag             (default: main)
#   PIS_NO_SETUP  1 = only download, do not run setup
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # the progress bar makes downloads many times slower in Windows PowerShell 5.1
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
function Say($m) { Write-Host ""; Write-Host $m -ForegroundColor Cyan }
function Get-Opt($name, $default) { $v = [Environment]::GetEnvironmentVariable($name); if ([string]::IsNullOrWhiteSpace($v)) { $default } else { $v } }

$dir  = Get-Opt "PIS_DIR"  "C:\PrivateImageStudio"
$repo = Get-Opt "PIS_REPO" "orailnoor/private-image-studio"
$ref  = Get-Opt "PIS_REF"  "main"
Say "Private Image Studio: installing into $dir"
if ($dir -match "OneDrive") { Write-Warning "That folder is inside OneDrive, which would try to sync gigabytes of model files. A folder outside it is better." }

$hasGit = [bool](Get-Command git -ErrorAction SilentlyContinue)
# an earlier install made from the zip (no .git) is updated from the zip again, even if git is installed now
$zipInstall = (Test-Path (Join-Path $dir "setup_windows.ps1")) -and -not (Test-Path (Join-Path $dir ".git"))
if (Test-Path (Join-Path $dir ".git")) {
  if (-not $hasGit) { throw "This install was made with git, but git is not available now. Install git from https://git-scm.com or reinstall into a new folder." }
  Write-Host "Found an existing install. Updating it (your images and model files are not touched)."
  git -C $dir fetch --quiet origin $ref
  if ($LASTEXITCODE -ne 0) { throw "Could not reach GitHub. Check the internet connection." }
  git -C $dir merge --ff-only --quiet FETCH_HEAD
  if ($LASTEXITCODE -ne 0) { throw "The folder has local changes that stop an automatic update. Run 'git status' inside $dir." }
} elseif ((Test-Path $dir) -and @(Get-ChildItem -Force $dir).Count -gt 0 -and -not (Test-Path (Join-Path $dir "setup_windows.ps1"))) {
  throw "$dir already exists and is not an empty install folder. Choose another place: `$env:PIS_DIR = 'D:\studio'"
} elseif ($hasGit -and -not $zipInstall) {
  git clone --quiet --depth 1 --branch $ref "https://github.com/$repo.git" $dir
  if ($LASTEXITCODE -ne 0) { throw "Could not download $repo (branch $ref)." }
} else {
  # no git: download the zip instead (the project updates itself later by running this installer again)
  if ($zipInstall) { Say "Updating the existing install from the zip" } else { Say "git was not found: downloading the zip instead" }
  $tmp = Join-Path ([IO.Path]::GetTempPath()) ("pis-" + [guid]::NewGuid().ToString("N"))
  New-Item -ItemType Directory -Force -Path $tmp | Out-Null
  try {
    $zip = Join-Path $tmp "src.zip"
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/$repo/archive/refs/heads/$ref.zip" -OutFile $zip
    Expand-Archive -Path $zip -DestinationPath $tmp -Force
    $src = Get-ChildItem -Directory $tmp | Where-Object { $_.Name -like "*-*" } | Select-Object -First 1
    if (-not $src) { throw "The downloaded zip had an unexpected layout." }
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Copy-Item -Path (Join-Path $src.FullName "*") -Destination $dir -Recurse -Force
  } finally { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
}

if ((Get-Opt "PIS_NO_SETUP" "0") -eq "1") { Say "Downloaded. Next:  cd $dir ; .\setup.bat"; return }
Set-Location $dir
powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $dir "setup_windows.ps1")
if ($LASTEXITCODE -ne 0) { throw "Setup did not finish. Fix the problem shown above and run this again: it continues where it stopped." }
Say "Done. Start it by double-clicking  start.bat  in $dir"
