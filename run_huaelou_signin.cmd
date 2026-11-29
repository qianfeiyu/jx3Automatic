@echo off
rem Daily 花萼楼 sign-in. Run this from an elevated terminal, or register it
rem as a Windows scheduled task with "Run with highest privileges".
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
".venv\Scripts\python.exe" -m jx3auto huaelou-signin >> "debug\scheduled_huaelou.log" 2>&1
exit /b %errorlevel%
