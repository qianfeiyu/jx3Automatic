"""三次标定：每次拖 200px + W 300ms，记录角度变化。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow

def norm(d):
    return (d + 540) % 360 - 180

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        for i in range(3):
            a1 = find_bearing_arrow(grab_window(info))
            if a1 is None:
                print(i, "no arrow"); break
            mouse.right_drag(dx=200, steps=20, step_ms=20)
            time.sleep(0.4)
            kb.hold("w", 300)
            time.sleep(0.8)
            a2 = find_bearing_arrow(grab_window(info))
            if a2 is None:
                print(i, "no arrow after"); break
            print(f"trial {i}: {a1[0]:.0f} -> {a2[0]:.0f}  delta {norm(a2[0]-a1[0]):.0f}")
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
