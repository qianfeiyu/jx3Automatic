"""对准后直线走向目标：角度>12 就只拖修正，否则 W 走；出现 F 提示就按 F。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow
from jx3auto.features.nav import task as navtask

RATIO = 11.1

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "bwalk2"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    _tpl, _mask, prompt = navtask.load_templates()
    try:
        for i in range(16):
            f = grab_window(info)
            p = navtask._multi_scale_match(f, prompt, 0.85)
            if p is not None:
                print(f"{i}: F prompt score={p[2]:.2f}")
                save_image(out / "prompt.png", f)
                kb.press("f", hold_ms=120)
                time.sleep(0.6)
                save_image(out / "after_f.png", grab_window(info))
                return 0
            a = find_bearing_arrow(f)
            if a is None:
                print(f"{i}: no arrow"); break
            ang = a[0]
            if abs(ang) > 20:
                raw = max(-1400, min(1400, int(ang * RATIO)))
                drag = raw if abs(raw) >= 250 else (250 if raw > 0 else -250)
                print(f"{i}: angle {ang:.0f} -> drag {drag}")
                mouse.right_drag(dx=drag, steps=25, step_ms=20)
                time.sleep(0.6)
                continue
            print(f"{i}: angle {ang:.0f} -> walk")
            kb.hold("w", 400)
            time.sleep(0.4)
        save_image(out / "end.png", grab_window(info))
        print("end")
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
