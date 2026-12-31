@echo off
setlocal
title Lotto Sheet OCR - Windows Firewall Setup

net session >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Please run this script as Administrator!
    echo Right-click setup_firewall.bat ^> "Run as administrator".
    pause
    exit /b 1
)

echo Adding Windows Firewall inbound rule for TCP port 8000 (Private/Local LAN)...
netsh advfirewall firewall delete rule name="Lotto Sheet OCR Server (TCP 8000)" >nul 2>&1
netsh advfirewall firewall add rule name="Lotto Sheet OCR Server (TCP 8000)" dir=in action=allow protocol=TCP localport=8000 profile=private

if errorlevel 1 (
    echo [ERROR] Failed to add firewall rule.
    pause
    exit /b 1
)

echo.
echo [OK] Inbound TCP port 8000 is now allowed on Private networks.
echo Your Windows Notebook on the same Wi-Fi/LAN can now connect to http://^<DESKTOP-IP^>:8000
echo.
pause
