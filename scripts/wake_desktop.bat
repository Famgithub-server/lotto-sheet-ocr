@echo off
setlocal
title Wake Desktop PC & Open Lotto Sheet OCR

REM ============================================================
REM  Configure your Desktop PC details below (one-time setup)
REM  Find MAC & IP on Desktop by running: ipconfig /all
REM ============================================================
set "DESKTOP_MAC=AA:BB:CC:DD:EE:FF"
set "DESKTOP_IP=192.168.1.100"
set "SERVER_PORT=8000"
set "TIMEOUT_SECONDS=90"
set "BROADCAST_IP=255.255.255.255"

if "%DESKTOP_MAC%"=="AA:BB:CC:DD:EE:FF" (
    echo [ERROR] Please edit wake_desktop.bat and set your real DESKTOP_MAC and DESKTOP_IP.
    echo See WAKE_ON_LAN.md for step-by-step instructions.
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0wake_desktop.ps1" ^
    -MacAddress "%DESKTOP_MAC%" ^
    -DesktopIp "%DESKTOP_IP%" ^
    -Port %SERVER_PORT% ^
    -TimeoutSeconds %TIMEOUT_SECONDS% ^
    -BroadcastIp "%BROADCAST_IP%"

set "RC=%ERRORLEVEL%"
if NOT "%RC%"=="0" (
    pause
    exit /b %RC%
)
