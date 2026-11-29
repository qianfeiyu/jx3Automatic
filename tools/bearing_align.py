"""对准循环：读角度→按 3.6px/度 拖→W 转身→重读，最多 6 次。"""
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
            print(f"{i}: angle {ang:.0f}")
            if abs(ang) <= 8:
                print("aligned"); break
            drag = int(ang * 3.6)
            mouse.right_drag(dx=drag, steps=20, step_ms=20)
            time.sleep(0.35)
            kb.hold("w", 250)
            time.sleep(0.6)
        save_image(Path("debug") / "align_end.png", grab_window(info))
        print("end", find_bearing_arrow(grab_window(info)))
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
