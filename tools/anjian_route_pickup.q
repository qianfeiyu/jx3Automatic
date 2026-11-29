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
MacroID=a7c4e2d8-6b19-4f3a-9c5e-2d8b1f4a6c90
Description=门派日常-接取任务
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
// 路线：活动任务接取点 → 柴柒（NPC）
// 用户实测版本（2026-10-28）：距离合适
// 段位映射（纠正）：疾跑段 = 一级 S1（双击W）
//                 纵跃段 = 一级 S2（空格大跳）
//                 逍遥游·一段 = 一级 S3（再按一次空格）
SetSimMode 1
Hwnd = Plugin.Window.Find("KGWin32App", 0)
If Hwnd = 0 Then
    MessageBox "没找到剑网3窗口"
    EndScript
End If
Call Plugin.Window.Active(Hwnd)
Delay 800

// 双击 W 进轻功，按住 W 疾跑（疾跑段）
KeyPress 87, 1
Delay 90
KeyPress 87, 1
Delay 90
KeyDown 87, 1
Delay 300

// 空格：纵跃段（大跳，一级 S2）
KeyPress 32, 1
Delay 90
// 空格：逍遥游·一段（一级 S3）
KeyPress 32, 1
Delay 1000

// 落地，松 W
KeyUp 87, 1
Delay 800
