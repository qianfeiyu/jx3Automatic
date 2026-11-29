@echo off
setlocal
chcp 437 >nul
cd /d "%~dp0"

rem --- self-elevate ---
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator rights ^(one UAC prompt^)...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo Registering scheduled task JX3-Flight-Record ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\setup_flight_task.ps1"

echo.
if exist "%~dp0debug\task_setup_flight.log" (
    type "%~dp0debug\task_setup_flight.log"
) else (
    echo [WARN] log not found - registration may have failed before writing.
)
echo.
echo If you see SETUP_OK above, the task is registered.
pause
