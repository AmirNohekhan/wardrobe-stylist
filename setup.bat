@echo off
REM Double-click to install everything Wardrobe Stylist needs, then start it.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 (
    echo.
    echo Setup stopped. Read the red message above, fix it, and run setup.bat again.
    pause
    exit /b 1
)
call "%~dp0run.bat"
