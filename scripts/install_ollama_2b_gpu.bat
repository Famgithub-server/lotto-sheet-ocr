@echo off
setlocal
title Lotto Sheet OCR - Install granite3.2-vision:2b (100%% GPU GTX 1650)

echo ============================================================
echo   Low-VRAM Local VLM Setup (GTX 1650 4 GB VRAM)
echo   Model: granite3.2-vision:2b (~2.4 GB - fits 100%% GPU)
echo ============================================================
echo.

set "OLLAMA_CMD="
where ollama >nul 2>&1
if "%ERRORLEVEL%"=="0" (
    set "OLLAMA_CMD=ollama"
) else if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
    set "OLLAMA_CMD=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
)

if not defined OLLAMA_CMD (
    echo [ERROR] Ollama is not installed or not found on PATH.
    echo         Checked PATH and "%LOCALAPPDATA%\Programs\Ollama\ollama.exe".
    echo         Please run scripts\install_ollama_gpu.bat first to install Ollama.
    echo.
    pause
    exit /b 1
)

echo [INFO] Using Ollama: %OLLAMA_CMD%
echo [INFO] Setting low-VRAM environment variables...
set "OLLAMA_FLASH_ATTENTION=1"
set "OLLAMA_KV_CACHE_TYPE=q8_0"
set "OLLAMA_MAX_LOADED_MODELS=1"
set "OLLAMA_NUM_PARALLEL=1"

echo.
echo [1/3] Checking Ollama service...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { Invoke-RestMethod -Uri 'http://localhost:11434/api/tags' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if not "%ERRORLEVEL%"=="0" (
    echo [INFO] Ollama server is not running. Starting in background...
    start "" /B "%OLLAMA_CMD%" serve >nul 2>&1
    timeout /t 3 /nobreak >nul
)

echo.
echo [2/3] Pulling granite3.2-vision:2b (~2.4 GB)...
"%OLLAMA_CMD%" pull granite3.2-vision:2b
if not "%ERRORLEVEL%"=="0" (
    echo.
    echo [ERROR] Failed to pull granite3.2-vision:2b.
    pause
    exit /b 1
)

echo.
echo [3/3] Warming up granite3.2-vision:2b (num_ctx=1024, num_predict=1)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$body = @{ model='granite3.2-vision:2b'; prompt='hi'; stream=$false; keep_alive='15m'; options=@{ num_ctx=1024; num_predict=1 } } | ConvertTo-Json -Depth 4; Invoke-RestMethod -Method Post -Uri 'http://localhost:11434/api/generate' -ContentType 'application/json' -Body $body -TimeoutSec 120 | Out-Null"
if not "%ERRORLEVEL%"=="0" (
    echo [WARN] Warm-up request failed. You can still use the model once Ollama is running.
)

echo.
echo [INFO] Active Ollama GPU/RAM status (ollama ps):
"%OLLAMA_CMD%" ps

echo.
echo [OK] granite3.2-vision:2b setup complete!
echo      Refresh the Web UI and select Hybrid or Ollama with granite3.2-vision:2b.
echo.
pause
exit /b 0
