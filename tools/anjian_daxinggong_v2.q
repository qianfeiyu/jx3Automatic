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
MacroID=8b3d5c21-7e4a-4b6f-9c0d-1f2a3b4c5d6e
Description=纯阳大轻功v2原语版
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
// 纯阳大轻功 v2：原语 + 状态机组合
// 运行前：站开阔地，角色落地、没在打坐/战斗
SetSimMode 1
Hwnd = Plugin.Window.Find("KGWin32App", 0)
If Hwnd = 0 Then
    MessageBox "没找到剑网3窗口"
    EndScript
End If
Call Plugin.Window.Active(Hwnd)
Delay 1200

// 起飞：一级 1/2 段快速空格到 3 段，4 段 Shift 进二级
Call 双击W()
Call 按空格(240)
Call 按空格(260)
Call 按空格(220)
Call 按Shift(350)
Call 按空格(350)
Call 按空格(1)

// 平飞：参数是毫秒
Call 平飞(1500)

// 降落：二级 4 段大提升 → 5 段大幅降落
Call 按空格(500)
Call 按Shift(400)
Call 松开W()
Delay 1200

// ---------------- 原语 ----------------
Sub 双击W()
    KeyPress 87, 1
    Delay 90
    KeyPress 87, 1
    Delay 90
    KeyDown 87, 1
    Delay 150
End Sub

Sub 按空格(等待毫秒)
    KeyPress 32, 1
    Delay 等待毫秒
End Sub

Sub 按Shift(等待毫秒)
    KeyPress 16, 1
    Delay 等待毫秒
End Sub

Sub 平飞(毫秒)
    Delay 毫秒
End Sub

Sub 松开W()
    KeyUp 87, 1
End Sub
