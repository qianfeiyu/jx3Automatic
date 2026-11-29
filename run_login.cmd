@echo off
rem 启动游戏并登录到世界（启动器 → 加载 → 登录 → 选角 → 进世界）。
rem 从管理员终端运行，或注册为计划任务。
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
".venv\Scripts\python.exe" -m jx3auto login >> "debug\scheduled_login.log" 2>&1
exit /b %errorlevel%
