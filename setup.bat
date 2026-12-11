@echo off
rem Windows setup: installs everything INSIDE this folder (Python, ComfyUI, the model files). Safe to run again.
rem   setup.bat                      everything
rem   setup.bat -SkipModels          backend only
rem   setup.bat -ModelsFrom D:\models   use model files you already have (no 16 GB download)
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_windows.ps1" %*
if errorlevel 1 (
  echo.
  echo Setup did not finish. Fix the problem shown above and run setup.bat again: it continues where it stopped.
  pause
  exit /b 1
)
echo.
pause
