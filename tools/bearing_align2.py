"""对准循环 v2：6.9px/度，拖完 W 300ms 转身。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        for i in range(6):
            a = find_bearing_arrow(grab_window(info))
            if a is None:
                print(f"{i}: no arrow"); break
            ang = a[0]
            if abs(ang) <= 10:
                print(f"{i}: aligned {ang:.0f}"); break
            drag = max(-1000, min(1000, int(ang * 6.9)))
            print(f"{i}: angle {ang:.0f} -> drag {drag}")
            # 先发一个右键抬起，避免上一次拖动的按键状态卡住
            from jx3auto.core.interception_mouse import InterceptionMouseStroke, INTERCEPTION_MOUSE_RIGHT_BUTTON_UP
            mouse.send([InterceptionMouseStroke(INTERCEPTION_MOUSE_RIGHT_BUTTON_UP, 0, 0, 0, 0, 0)])
            time.sleep(0.1)
            mouse.right_drag(dx=drag, steps=25, step_ms=20)
            time.sleep(0.35)
            kb.hold("w", 300)
            time.sleep(0.7)
        save_image(Path("debug") / "align2_end.png", grab_window(info))
        a = find_bearing_arrow(grab_window(info))
        print("end", None if a is None else round(a[0], 1))
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
