@echo off
setlocal
title Lotto Sheet OCR - Install Desktop Autostart

set "TARGET_BAT=%~dp0start_server.bat"
set "WORK_DIR=%~dp0.."
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_DIR%\LottoSheetOCR.lnk"

if not exist "%TARGET_BAT%" (
    echo [ERROR] Could not find %TARGET_BAT%
    pause
    exit /b 1
)

echo Creating Windows Startup shortcut:
echo   %SHORTCUT_PATH%
echo   -^> %TARGET_BAT%

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$sc = $ws.CreateShortcut('%SHORTCUT_PATH%'); " ^
  "$sc.TargetPath = '%TARGET_BAT%'; " ^
  "$sc.WorkingDirectory = '%WORK_DIR%'; " ^
  "$sc.WindowStyle = 7; " ^
  "$sc.Description = 'Auto-start Lotto Sheet OCR Server for LAN Notebook'; " ^
  "$sc.Save()"

if errorlevel 1 (
    echo [ERROR] Failed to create startup shortcut.
    pause
    exit /b 1
)

echo.
echo [OK] Shortcut installed! The server will now auto-start minimized whenever Windows signs in.
echo TIP: For fully unattended Wake-on-LAN, also configure automatic Windows sign-in
echo      (or schedule start_server.bat in Task Scheduler "At startup").
echo.
pause
