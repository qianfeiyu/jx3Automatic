"""对准+走近目标：距离<3 就按 F；角度大就只拖，否则走。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow
from jx3auto.features.nav.distance import read_distance

RATIO = 11.1
CLAMP = 500

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "navfinal"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        for i in range(30):
            f = grab_window(info)
            d = read_distance(f)
            a = find_bearing_arrow(f)
            ang = None if a is None else a[0]
            print(f"{i}: dist={d} angle={None if ang is None else round(ang)}")
            if d is not None and d < 3.0:
                print("arrived -> press F")
                kb.press("f", hold_ms=120)
                time.sleep(0.8)
                save_image(out / "after_f.png", grab_window(info))
                return 0
            if ang is not None and abs(ang) > 15:
                drag = max(-CLAMP, min(CLAMP, int(ang * RATIO)))
                for attempt in range(3):
                    mouse.right_drag(dx=drag, steps=25, step_ms=20)
                    time.sleep(0.6)
                    b = find_bearing_arrow(grab_window(info))
                    if b is not None and abs(((b[0] - ang) + 540) % 360 - 180) > 3:
                        break
                continue
            kb.hold("w", 300)
            time.sleep(0.3)
        save_image(out / "end.png", grab_window(info))
        print("end")
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
