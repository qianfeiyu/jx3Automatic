"""对准 v3：只拖动不移动，11.8px/度。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    mouse = InterceptionMouse(); mouse.open()
    try:
        for i in range(8):
            a = find_bearing_arrow(grab_window(info))
            if a is None:
                print(f"{i}: no arrow"); break
            ang = a[0]
            if abs(ang) <= 10:
                print(f"{i}: aligned {ang:.0f}"); break
            drag = max(-1400, min(1400, int(ang * 11.8)))
            print(f"{i}: angle {ang:.0f} -> drag {drag}")
            mouse.right_drag(dx=drag, steps=25, step_ms=20)
            time.sleep(0.8)
        save_image(Path("debug") / "align3_end.png", grab_window(info))
        a = find_bearing_arrow(grab_window(info))
        print("end", None if a is None else round(a[0], 1))
    finally:
        mouse.close()
    return 0

raise SystemExit(main())
