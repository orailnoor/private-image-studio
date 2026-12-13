@echo off
rem Remove what setup installed in this folder (asks first).  options: -KeepModels  -Images  -Yes
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall_windows.ps1" %*
echo.
pause
