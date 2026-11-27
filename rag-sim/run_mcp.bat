@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
title rag-lab MCP server (http://127.0.0.1:8780/mcp)

set PY=
where py >nul 2>&1 && set PY=py -3
if not defined PY (
    where python >nul 2>&1 && set PY=python
)
if not defined PY (
    echo.
    echo   [ERROR] Python not found. Install Python and run again.
    echo.
    pause
    exit /b 1
)

%PY% mcp_server.py --http

echo.
pause
