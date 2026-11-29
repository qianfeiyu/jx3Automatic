[General]
SyntaxVersion=2
BeginHotkey=121
BeginHotkeyMod=0
PauseHotkey=0
PauseHotkeyMod=0
StopHotkey=123
StopHotkeyMod=0
RunOnce=1
EnableWindow=
MacroID=6f1c2f7e-5a44-4f0e-9d3a-2b7c1e8a9d10
Description=纯阳大轻功试验
Enable=1
AutoRun=0
[Repeat]
Type=0
Number=1
[SetupUI]
Type=2
QUI=
[Relative]
SetupOCXFile=
[Comment]

[Script]
// 纯阳大轻功·试验版
// 运行前：站在开阔地，角色落地、没在打坐/战斗
SetSimMode 1
Hwnd = Plugin.Window.Find("KGWin32App", 0)
If Hwnd = 0 Then
    MessageBox "没找到剑网3窗口"
    EndScript
End If
Call Plugin.Window.Active(Hwnd)
Delay 1200

// 双击 W 进轻功模式，然后按住 W
KeyPress 87, 1
Delay 90
KeyPress 87, 1
Delay 90
KeyDown 87, 1
Delay 150

// 一级 2 段：大跳
KeyPress 32, 1
Delay 240
// 一级 3 段：小爬升
KeyPress 32, 1
Delay 260
// 一级 4 段：小爬升
KeyPress 32, 1
Delay 220

// 一级 4 段按 Shift → 二级 1 段
KeyPress 16, 1
Delay 350
// 二级 2 段
KeyPress 32, 1
Delay 350
// 二级 3 段：平飞
KeyPress 32, 1

// 平飞 1.5 秒
Delay 1500

// 二级 4 段：大提升
KeyPress 32, 1
Delay 500
// 二级 5 段：大幅降落
KeyPress 16, 1
Delay 400
KeyUp 87, 1
Delay 1500
