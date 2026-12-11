@echo off
rem Double-click to start Private Image Studio on Windows. It sets itself up the first time. Close this window to stop it.
setlocal
cd /d "%~dp0"
set "PY=%~dp0venv\Scripts\python.exe"
set NEEDSETUP=0
if not exist ".setup-complete" set NEEDSETUP=1
if not exist "%PY%" set NEEDSETUP=1
if "%NEEDSETUP%"=="0" ( "%PY%" -c "import aiohttp, torch" 2>nul || set NEEDSETUP=1 )
if "%NEEDSETUP%"=="1" (
  echo Setting up Private Image Studio inside %~dp0 ^(first run only; this takes a while^)...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_windows.ps1"
  if errorlevel 1 (
    echo.
    echo Setup did not finish. Fix the problem shown above, then start this again: it continues where it stopped.
    pause
    exit /b 1
  )
)
"%PY%" -m image_studio --root "%~dp0." %*
pause
