@echo off
rem Double-click to start Private Image Studio on Windows. It sets itself up the first time. Close this window to stop it.
rem (No parenthesised blocks that print the folder path: a folder name like "studio (1)" would break them.)
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PY=%~dp0venv\Scripts\python.exe"
if not exist ".setup-complete" goto setup
if not exist "%PY%" goto setup
"%PY%" -c "import aiohttp, torch" >nul 2>nul
if errorlevel 1 goto setup
goto run

:setup
echo Setting up Private Image Studio in this folder. First run only, this takes a while...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_windows.ps1"
if errorlevel 1 goto failed

:run
"%PY%" -m image_studio --root "%~dp0." %*
pause
exit /b 0

:failed
echo.
echo Setup did not finish. Fix the problem shown above, then start this again: it continues where it stopped.
pause
exit /b 1
