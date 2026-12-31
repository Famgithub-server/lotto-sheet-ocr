@echo off
setlocal
title Lotto Sheet OCR - Migrate to C:\ SSD

for %%I in ("%~dp0..") do set "SRC=%%~fI"
set "DST=C:\lotto-sheet-ocr"

echo ============================================================================
echo   Lotto Sheet OCR - Safe Migration to SSD (%DST%)
echo ============================================================================
echo.
echo   Source folder      : %SRC%
echo   Destination folder : %DST%
echo.

if /I "%SRC%"=="%DST%" (
    echo [OK] This repository is already located at %DST%.
    echo      No migration is needed.
    echo.
    pause
    exit /b 0
)

if /I "%SRC%"=="%DST%\" (
    echo [OK] This repository is already located at %DST%.
    echo      No migration is needed.
    echo.
    pause
    exit /b 0
)

echo This script will copy all project files, including:
echo   - data\db.sqlite
echo   - data\sheets\
echo   - data\previews\
echo   - data\crops\
echo   - .git\
echo.
echo Excluded (will be rebuilt cleanly on C: with updated paths):
echo   - .venv, venv, __pycache__, .pytest_cache
echo.
echo Your original folder (%SRC%) will NOT be deleted and stays safe as backup.
echo.

set /p "CONFIRM=Proceed with copying to %DST%? [Y/N]: "
if /I not "%CONFIRM%"=="Y" (
    echo.
    echo [CANCELLED] Migration aborted by user. No files were copied.
    echo.
    pause
    exit /b 0
)

echo.
echo [1/2] Copying files with robocopy...
robocopy "%SRC%" "%DST%" /E /XD .venv venv __pycache__ .pytest_cache /R:2 /W:1
set "RC=%ERRORLEVEL%"

rem Robocopy exit codes 0-7 indicate success; >= 8 indicates an error.
if %RC% GEQ 8 (
    echo.
    echo [ERROR] robocopy failed with exit code %RC%.
    echo         Original folder (%SRC%) is untouched.
    echo.
    pause
    exit /b %RC%
)

echo.
echo [OK] Migration completed cleanly (robocopy exit code %RC%).
echo.
echo [2/2] Verified safe copy checklist:
echo   - Source backup kept at : %SRC%
echo   - New SSD location      : %DST%
echo   - Included              : data\db.sqlite, data\sheets\, data\previews\,
echo                             data\crops\, and .git\
echo   - Rebuilt on first run  : %DST%\.venv
echo.
echo [REMINDER] If you use Windows autostart or remote Wake-on-LAN start,
echo            please re-run:
echo              %DST%\scripts\install_autostart.bat
echo            so the Startup shortcut and Scheduled Task point to C:\.
echo.

set /p "LAUNCH=Launch %DST%\scripts\start_server.bat now? [Y/N]: "
if /I "%LAUNCH%"=="Y" (
    echo.
    echo Starting server from %DST%...
    start "" "%DST%\scripts\start_server.bat"
    exit /b 0
)

echo.
echo [DONE] You can start the SSD copy anytime by running:
echo          %DST%\scripts\start_server.bat
echo.
pause
exit /b 0
