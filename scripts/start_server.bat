@echo off
setlocal enabledelayedexpansion
title Lotto Sheet OCR Server (Desktop Host)

cd /d "%~dp0\.."

echo ============================================================
echo   Lotto Sheet OCR ^& Calculation Server (Windows LAN Host)
echo ============================================================

if exist ".venv\Scripts\activate.bat" (
    echo [INFO] Activating virtual environment: .venv
    call ".venv\Scripts\activate.bat"
) else if exist "venv\Scripts\activate.bat" (
    echo [INFO] Activating virtual environment: venv
    call "venv\Scripts\activate.bat"
) else (
    echo [WARN] No virtual environment found. Using system Python.
)

set "LAN_IP=127.0.0.1"
for /f "usebackq delims=" %%I in (`python -c "from backend.config import get_local_lan_ip; print(get_local_lan_ip())" 2^>nul`) do (
    set "LAN_IP=%%I"
)

echo.
echo   Local URL   : http://127.0.0.1:8000
echo   Notebook URL: http://!LAN_IP!:8000
echo   API Docs    : http://!LAN_IP!:8000/docs
echo   Inbox Folder: %CD%\data\inbox
echo.
echo Keep this window open while scanning or reviewing on the Notebook.
echo Press Ctrl+C to stop the server.
echo ============================================================
echo.

python -m uvicorn backend.app:app --host 0.0.0.0 --port 8000
if errorlevel 1 (
    echo.
    echo [ERROR] Server stopped with an error. Check that dependencies are installed:
    echo         pip install -r requirements.txt
    pause
)
