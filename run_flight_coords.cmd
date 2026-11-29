@echo off
chcp 65001 >nul
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
echo 坐标通道自检：能打印出 x/y/z 才算通（10 秒）
.venv\Scripts\python.exe -m jx3auto flight --coords --seconds 10
echo.
echo 按任意键关闭窗口
pause >nul
