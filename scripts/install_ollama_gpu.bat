@echo off
setlocal
title Lotto Sheet OCR - Install Ollama GPU (qwen2.5vl:3b)

echo ============================================================
echo   Optional Tier-2 Local VLM Setup (GTX 1650 4 GB VRAM)
echo   Installs Ollama and pulls qwen2.5vl:3b (~2.4 GB VRAM)
echo ============================================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_and_start.ps1" -InstallOllama -SkipUpdate -SkipPython -CheckOnly
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if "%EXIT_CODE%"=="0" (
    echo [OK] Ollama GPU setup complete! Restart scripts\start_server.bat to use it.
) else (
    echo [ERROR] Ollama GPU setup exited with code %EXIT_CODE%.
)
pause
exit /b %EXIT_CODE%
