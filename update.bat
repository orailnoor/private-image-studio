@echo off
rem Update Private Image Studio to the latest version. Close the app first.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_windows.ps1"
if errorlevel 1 ( echo. & echo The update did not finish. Fix the problem shown above and run update.bat again. )
echo.
pause
