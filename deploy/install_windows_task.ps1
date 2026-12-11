# Run Ideogram Studio when you log in (Windows Task Scheduler, current user). UNTESTED.
#   powershell -ExecutionPolicy Bypass -File .\deploy\install_windows_task.ps1
#   powershell -ExecutionPolicy Bypass -File .\deploy\install_windows_task.ps1 -Remove
param([switch]$Remove)
$name = "Ideogram Studio"
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; Write-Host "Removed."; exit }
$app  = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$root = if ($env:IDEOGRAM_ROOT) { $env:IDEOGRAM_ROOT } elseif (Test-Path (Join-Path $app "venv\Scripts\python.exe")) { $app } else { Join-Path $env:USERPROFILE "ideogram-app" }
$py   = Join-Path $root "venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Could not find $py. Run setup_windows.ps1 first." }
$action  = New-ScheduledTaskAction -Execute $py -Argument "-m ideogram_studio --root `"$root`" --no-browser --log-file `"$root\studio.log`"" -WorkingDirectory $app
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set     = New-ScheduledTaskSettingsSet -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $set -Description "Ideogram Studio web UI" -Force | Out-Null
Start-ScheduledTask -TaskName $name
Write-Host "Installed and started. Open http://127.0.0.1:7860"
Write-Host "To require a password set the IDEOGRAM_TOKEN user environment variable before installing."
