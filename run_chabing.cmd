@echo off
rem 自动获取茶饼（红尘侠影 → 每日茶饼）。从管理员终端运行，或注册为计划任务。
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
".venv\Scripts\python.exe" -m jx3auto chabing >> "debug\scheduled_chabing.log" 2>&1
exit /b %errorlevel%
