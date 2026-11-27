@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set HF_HUB_OFFLINE=1
if not exist ".venv\Scripts\python.exe" goto novenv
start "" http://127.0.0.1:8790/
".venv\Scripts\python.exe" server.py
if errorlevel 1 pause
goto :eof
:novenv
echo [ERROR] .venv not found. See README.md install steps.
pause
