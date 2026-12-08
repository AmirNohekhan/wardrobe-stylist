@echo off
REM Starts Wardrobe Stylist. Runs setup first if it has never been run.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup
".venv\Scripts\python.exe" -c "import streamlit, ollama" 2>nul || goto setup
goto start
:setup
call "%~dp0setup.bat"
exit /b
:start
echo Starting Wardrobe Stylist. Keep this window open while you use the app.
".venv\Scripts\python.exe" -m streamlit run app.py --server.headless false --browser.gatherUsageStats false
pause
