@echo off
setlocal
title Lotto Sheet OCR - Install Desktop Autostart

for %%I in ("%~dp0..") do set "ROOT=%%~fI"
set "TARGET_BAT=%ROOT%\scripts\start_server.bat"
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_DIR%\LottoSheetOCR.lnk"
set "TASK_NAME=LottoOCRServer"

if not exist "%TARGET_BAT%" (
    echo [ERROR] Could not find %TARGET_BAT%
    pause
    exit /b 1
)

echo [1/2] Creating Windows Startup shortcut:
echo   %SHORTCUT_PATH%
echo   -^> %TARGET_BAT%

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ws = New-Object -ComObject WScript.Shell; " ^
  "$sc = $ws.CreateShortcut('%SHORTCUT_PATH%'); " ^
  "$sc.TargetPath = '%TARGET_BAT%'; " ^
  "$sc.WorkingDirectory = '%ROOT%'; " ^
  "$sc.WindowStyle = 7; " ^
  "$sc.Description = 'Auto-start Lotto Sheet OCR Server for LAN Notebook'; " ^
  "$sc.Save()"

if errorlevel 1 (
    echo [ERROR] Failed to create startup shortcut.
    pause
    exit /b 1
)
echo [OK] Startup shortcut installed!

echo.
echo [2/2] Registering Windows Scheduled Task "%TASK_NAME%" (for remote start via wake_desktop.bat)...
schtasks /create /tn "%TASK_NAME%" /tr "\"%ROOT%\scripts\start_server.bat\"" /sc onlogon /f
if errorlevel 1 (
    echo [WARN] Could not register Scheduled Task "%TASK_NAME%".
    echo        Right-click install_autostart.bat and choose "Run as administrator"
    echo        if you want the Notebook's wake_desktop.bat to start the server remotely.
) else (
    echo [OK] Scheduled Task "%TASK_NAME%" registered!
)

echo.
echo [DONE] Desktop autostart setup complete.
echo TIP: For fully unattended Wake-on-LAN, also configure automatic Windows sign-in
echo      (or change "%TASK_NAME%" in Task Scheduler to trigger "At startup").
echo.
pause
