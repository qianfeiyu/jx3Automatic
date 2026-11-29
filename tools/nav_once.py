"""对准（只拖，限幅500）+ 走向目标（步长递减，出现F就按F）。"""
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
CLAMP = 500

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "navonce"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    _tpl, _mask, prompt = navtask.load_templates()
    try:
        # 1) 只拖对准（最多 10 次）
        for i in range(10):
            a = find_bearing_arrow(grab_window(info))
            if a is None:
                print(f"align {i}: no arrow"); break
            ang = a[0]
            if abs(ang) <= 10:
                print(f"align {i}: ok {ang:.0f}"); break
            drag = max(-CLAMP, min(CLAMP, int(ang * RATIO)))
            print(f"align {i}: angle {ang:.0f} -> drag {drag}")
            for attempt in range(3):
                mouse.right_drag(dx=drag, steps=25, step_ms=20)
                time.sleep(0.7)
                b = find_bearing_arrow(grab_window(info))
                if b is not None and abs(((b[0] - ang) + 540) % 360 - 180) > 3:
                    break
                print(f"  retry {attempt+1}")
        # 2) 走
        for i in range(24):
            f = grab_window(info)
            p = navtask._multi_scale_match(f, prompt, 0.85)
            if p is not None:
                print(f"walk {i}: F prompt {p[2]:.2f}")
                kb.press("f", hold_ms=120)
                time.sleep(0.6)
                save_image(out / "after_f.png", grab_window(info))
                return 0
            a = find_bearing_arrow(f)
            if a is None:
                print(f"walk {i}: no arrow"); break
            ang = a[0]
            if abs(ang) > 25:
                drag = max(-CLAMP, min(CLAMP, int(ang * RATIO)))
                print(f"walk {i}: angle {ang:.0f} -> drag {drag}")
                mouse.right_drag(dx=drag, steps=25, step_ms=20)
                time.sleep(0.6)
                continue
            step = 400 if i < 6 else 250 if i < 12 else 160
            print(f"walk {i}: angle {ang:.0f} -> walk {step}ms")
            kb.hold("w", step)
            time.sleep(0.35)
        save_image(out / "end.png", grab_window(info))
        print("end")
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
