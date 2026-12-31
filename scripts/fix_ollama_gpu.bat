@echo off
setlocal EnableDelayedExpansion
title Lotto Sheet OCR - Fix and Optimize Ollama GPU (GTX 1650 4 GB)

echo ============================================================
echo   Ollama GPU Diagnostic and Optimizer for GTX 1650 4 GB VRAM
echo ============================================================
echo.

echo [1/4] Checking NVIDIA GPU and driver via nvidia-smi...
where nvidia-smi >nul 2>&1
if errorlevel 1 (
    echo [WARNING] nvidia-smi was not found on PATH.
    echo           Please install or update the NVIDIA GeForce Driver
    echo           from https://www.nvidia.com/Download/index.aspx
    echo           and reboot your PC so Ollama can use CUDA GPU VRAM.
    goto :set_env
)

set "GPU_FOUND=0"
for /f "usebackq tokens=1-4 delims=," %%A in (`nvidia-smi --query-gpu^=name^,driver_version^,memory.total^,memory.free --format^=csv^,noheader 2^>nul`) do (
    set "GPU_FOUND=1"
    set "GPU_NAME=%%A"
    set "GPU_DRIVER=%%B"
    set "GPU_TOTAL=%%C"
    set "GPU_FREE=%%D"
    for /f "tokens=* delims= " %%X in ("!GPU_NAME!") do set "GPU_NAME=%%X"
    for /f "tokens=* delims= " %%X in ("!GPU_DRIVER!") do set "GPU_DRIVER=%%X"
    for /f "tokens=* delims= " %%X in ("!GPU_TOTAL!") do set "GPU_TOTAL=%%X"
    for /f "tokens=* delims= " %%X in ("!GPU_FREE!") do set "GPU_FREE=%%X"

    echo   GPU Name      : !GPU_NAME!
    echo   Driver Version: !GPU_DRIVER!
    echo   Total VRAM    : !GPU_TOTAL!
    echo   Free VRAM     : !GPU_FREE!

    call :check_driver "!GPU_DRIVER!"
)

if "!GPU_FOUND!"=="0" (
    echo [WARNING] nvidia-smi did not return any GPU info.
    echo           Please verify or update your NVIDIA GeForce Driver.
)

:set_env
echo.
echo [2/4] Setting low-VRAM Ollama environment variables for this user...
setx OLLAMA_FLASH_ATTENTION 1 >nul
setx OLLAMA_KV_CACHE_TYPE q8_0 >nul
setx OLLAMA_MAX_LOADED_MODELS 1 >nul
setx OLLAMA_NUM_PARALLEL 1 >nul

set "OLLAMA_FLASH_ATTENTION=1"
set "OLLAMA_KV_CACHE_TYPE=q8_0"
set "OLLAMA_MAX_LOADED_MODELS=1"
set "OLLAMA_NUM_PARALLEL=1"

echo   OLLAMA_FLASH_ATTENTION   = 1
echo   OLLAMA_KV_CACHE_TYPE     = q8_0
echo   OLLAMA_MAX_LOADED_MODELS = 1
echo   OLLAMA_NUM_PARALLEL      = 1

echo.
echo [3/4] Restarting Ollama service with new GPU settings...
taskkill /IM ollama.exe /F >nul 2>&1
taskkill /IM "ollama app.exe" /F >nul 2>&1
timeout /t 1 /nobreak >nul

set "OLLAMA_EXE="
where ollama >nul 2>&1
if not errorlevel 1 (
    set "OLLAMA_EXE=ollama"
) else if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" (
    set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
)

if not defined OLLAMA_EXE (
    echo [ERROR] Ollama executable was not found.
    echo         Run scripts\install_ollama_gpu.bat first.
    pause
    exit /b 1
)

start "Ollama Serve" /min "%OLLAMA_EXE%" serve
echo   Waiting 3 seconds for Ollama server to start...
timeout /t 3 /nobreak >nul

echo.
echo [4/4] Running tiny warm-up test for qwen2.5vl:3b and checking ollama ps...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $b = @{ model = 'qwen2.5vl:3b'; prompt = '1'; stream = $false; keep_alive = '15m'; options = @{ temperature = 0; num_ctx = 1024; num_predict = 1 } } | ConvertTo-Json -Depth 4; Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/generate' -Method Post -ContentType 'application/json' -Body $b -TimeoutSec 60 | Out-Null; Write-Host '[OK] Warm-up completed.' } catch { Write-Host ('[WARNING] Warm-up test failed: ' + $_.Exception.Message) }"

echo.
echo --- ollama ps ---
"%OLLAMA_EXE%" ps
echo -----------------
echo.
echo If PROCESSOR shows GPU percentage above 0%%, GPU acceleration is active.
echo If it still shows 100%% CPU:
echo   1. Update NVIDIA GeForce Driver to latest version and reboot.
echo   2. Close GPU-heavy apps like Chrome tabs, games, or video players to free VRAM.
echo   3. Restart scripts\start_server.bat and check the GPU badge in the web UI.
echo.
pause
exit /b 0

:check_driver
set "DRV_FULL=%~1"
set "DRV_MAJOR="
for /f "tokens=1 delims=." %%M in ("%DRV_FULL%") do set "DRV_MAJOR=%%M"
echo %DRV_MAJOR%| findstr /r "^[0-9][0-9]*$" >nul
if errorlevel 1 exit /b 0
if %DRV_MAJOR% LSS 531 (
    echo.
    echo [WARNING] NVIDIA Driver %DRV_FULL% is older than 531.
    echo           Ollama CUDA acceleration requires driver 531 or newer.
    echo           Please update your NVIDIA GeForce Driver and reboot.
)
exit /b 0
