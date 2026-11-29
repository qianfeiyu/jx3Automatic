"""一次方向修正循环：读箭头角度 → 右键转 → W 一步 → 再读。"""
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
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        f = grab_window(info)
        r1 = find_bearing_arrow(f)
        print("angle1", None if r1 is None else round(r1[0], 1))
        if r1 is not None and abs(r1[0]) > 8:
            drag = int(r1[0] * 13 * 1.3)
            print("drag", drag)
            mouse.right_drag(dx=drag, steps=20)
            time.sleep(0.4)
            kb.hold("w", 200)
            time.sleep(0.6)
        f2 = grab_window(info)
        r2 = find_bearing_arrow(f2)
        print("angle2", None if r2 is None else round(r2[0], 1))
        save_image(Path("debug") / "bearing_test.png", f2)
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
