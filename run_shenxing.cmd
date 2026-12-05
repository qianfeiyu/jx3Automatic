@echo off
rem 神行千里传送（默认纯阳·太极广场；可追加 --to 目的地）。
rem 需要管理员权限（游戏会丢弃普通进程的合成点击），从管理员终端运行，
rem 或注册为计划任务 JX3-Shenxing 后由 schtasks /run 拉起。
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
".venv\Scripts\python.exe" -m jx3auto shenxing %* >> "debug\scheduled_shenxing.log" 2>&1
exit /b %errorlevel%
