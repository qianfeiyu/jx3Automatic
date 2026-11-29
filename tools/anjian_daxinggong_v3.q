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
MacroID=3c9a1e6b-2f74-4d81-8a55-6e0b7c9d2a14
Description=纯阳大轻功v3三档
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
// 纯阳大轻功 v3：短/中/长三档 + 原语
// 运行前：站开阔地，角色落地、没在打坐/战斗
// ===== 参数（按需改）=====
模式 = 2            // 1=短距离 2=中距离 3=长距离
平飞毫秒 = 22000     // 中距离平飞时长
长飞毫秒 = 3000      // 长距离：每段按住 W 的时长
长飘毫秒 = 2000      // 长距离：每段松开 W 飘的时长
长循环次数 = 8       // 长距离：循环几轮
// ========================

SetSimMode 1
Hwnd = Plugin.Window.Find("KGWin32App", 0)
If Hwnd = 0 Then
    MessageBox "没找到剑网3窗口"
    EndScript
End If
Call Plugin.Window.Active(Hwnd)
Delay 1200

If 模式 = 1 Then
    Call 短距离()
ElseIf 模式 = 2 Then
    Call 中距离()
Else
    Call 长距离()
End If

// ---------------- 三档 ----------------
Sub 短距离()
    Call 双击W()
    Call 按空格(220)
    Call 按空格(260)
    Call 按空格(240)
    Call 按空格(300)
    Call 按空格(400)
    Call 松开W()
    Delay 1500
End Sub

Sub 中距离()
    Call 起飞二级()
    Delay 平飞毫秒
    Call 降落()
End Sub

Sub 长距离()
    Call 起飞二级()
    i = 0
    While i < 长循环次数
        Delay 长飞毫秒
        Call 松开W()
        Delay 长飘毫秒
        Call 按住W()
        i = i + 1
    Wend
    Call 降落()
End Sub

Sub 起飞二级()
    Call 双击W()
    Call 按空格(240)
    Call 按空格(260)
    Call 按空格(220)
    Call 按Shift(350)
    Call 按空格(350)
    Call 按空格(1)
End Sub

Sub 降落()
    Call 按空格(500)
    Call 按Shift(400)
    Call 松开W()
    Delay 1500
End Sub

// ---------------- 原语 ----------------
Sub 双击W()
    KeyPress 87, 1
    Delay 90
    KeyPress 87, 1
    Delay 90
    KeyDown 87, 1
    Delay 150
End Sub

Sub 按住W()
    KeyDown 87, 1
End Sub

Sub 松开W()
    KeyUp 87, 1
End Sub

Sub 按空格(等待毫秒)
    KeyPress 32, 1
    Delay 等待毫秒
End Sub

Sub 按Shift(等待毫秒)
    KeyPress 16, 1
    Delay 等待毫秒
End Sub
