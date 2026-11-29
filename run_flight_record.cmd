@echo off
chcp 65001 >nul
cd /d "%~dp0"
set JX3_CAPTURE_METHOD=screen
echo ============================================
echo  大轻功示教采集
echo  1) 游戏保持 2560x1351 全屏前台
echo  2) 听到"嘀"一声后切回游戏，倒计时结束就起飞
echo  3) 按住 W，按你的习惯按空格/Shift
echo ============================================
.venv\Scripts\python.exe -m jx3auto flight --record --seconds 30 --countdown 5
echo.
echo 采完了，按任意键关闭窗口
pause >nul
