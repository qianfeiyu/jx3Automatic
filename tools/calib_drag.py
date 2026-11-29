"""标定：右键拖 200px 后，箭头角度变化多少（= 实际转过的角度）。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        a1 = find_bearing_arrow(grab_window(info))
        print("before", None if a1 is None else round(a1[0], 1))
        mouse.right_drag(dx=200, steps=20, step_ms=20)
        time.sleep(0.4)
        kb.hold("w", 200)
        time.sleep(0.7)
        a2 = find_bearing_arrow(grab_window(info))
        print("after ", None if a2 is None else round(a2[0], 1))
        if a1 is not None and a2 is not None:
            print("delta deg", round((a2[0] - a1[0] + 540) % 360 - 180, 1))
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
