"""只拖不走的转动测试：拖动后角度是否变化。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    mouse = InterceptionMouse(); mouse.open()
    try:
        a1 = find_bearing_arrow(grab_window(info))
        print("before", None if a1 is None else round(a1[0], 1))
        mouse.right_drag(dx=int(sys.argv[1]) if len(sys.argv) > 1 else 400, steps=25, step_ms=20)
        time.sleep(0.8)
        a2 = find_bearing_arrow(grab_window(info))
        print("after ", None if a2 is None else round(a2[0], 1))
    finally:
        mouse.close()
    return 0

raise SystemExit(main())
