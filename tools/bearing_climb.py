"""爬山式对准：小步转+W，误差减小就继续同向，变大就反向。"""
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
    direction = 1
    last = None
    try:
        for i in range(18):
            a = find_bearing_arrow(grab_window(info))
            if a is None:
                print(f"{i}: no arrow"); break
            ang = a[0]
            if abs(ang) <= 8:
                print(f"{i}: aligned {ang:.0f}"); break
            if last is not None and abs(ang) >= last:
                direction = -direction
            drag = direction * 60
            print(f"{i}: angle {ang:.0f} err {abs(ang):.0f} dir {direction} drag {drag}")
            mouse.right_drag(dx=drag, steps=8, step_ms=20)
            time.sleep(0.3)
            kb.hold("w", 250)
            time.sleep(0.5)
            last = abs(ang)
        save_image(Path("debug") / "climb_end.png", grab_window(info))
        print("end", find_bearing_arrow(grab_window(info)))
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
