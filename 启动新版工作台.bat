@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo [BingVBox Studio] Launching workbench...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0launch_studio.ps1"
if errorlevel 1 (
    echo.
    echo [BingVBox Studio] Launch failed. Please check the message above.
    pause
    exit /b 1
)
endlocal
