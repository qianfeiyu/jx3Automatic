"""单次：右键拖 N 像素 + W 转身，读出角度变化。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow

def main():
    drag = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        a1 = find_bearing_arrow(grab_window(info))
        print("before", round(a1[0], 1) if a1 else None)
        mouse.right_drag(dx=drag, steps=25, step_ms=20)
        time.sleep(0.4)
        kb.hold("w", 300)
        time.sleep(0.7)
        a2 = find_bearing_arrow(grab_window(info))
        print("after ", round(a2[0], 1) if a2 else None)
        if a1 and a2:
            print("delta", round((a2[0] - a1[0] + 540) % 360 - 180, 1))
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
