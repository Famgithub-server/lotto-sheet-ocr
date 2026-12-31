@echo off
setlocal
title Lotto Sheet OCR Server (Desktop Host)

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update_and_start.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [ERROR] Server launcher exited with code %EXIT_CODE%.
    pause
)
exit /b %EXIT_CODE%
