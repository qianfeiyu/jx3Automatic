@echo off
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
".venv\Scripts\python.exe" tools\elevated_probe.py
exit /b %errorlevel%
