"""用方向箭头反馈走向目标：读角→修正→走→检查 F 提示。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.bearing import find_bearing_arrow
from jx3auto.features.nav import task as navtask

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "bwalk"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    tpl, mask, prompt = navtask.load_templates()
    try:
        for i in range(8):
            f = grab_window(info)
            p = navtask._multi_scale_match(f, prompt, 0.85)
            if p is not None:
                print(f"step {i}: F prompt found score={p[2]:.2f}")
                save_image(out / "prompt.png", f)
                return 0
            a = find_bearing_arrow(f)
            if a is not None and abs(a[0]) > 10:
                drag = int(a[0] * 3.1)
                print(f"step {i}: angle {a[0]:.0f} -> drag {drag}")
                mouse.right_drag(dx=drag, steps=20)
                time.sleep(0.35)
                kb.hold("w", 600)
                time.sleep(0.5)
                continue
            print(f"step {i}: angle {None if a is None else round(a[0],1)} -> walk 400ms")
            kb.hold("w", 400)
            time.sleep(0.35)
        f = grab_window(info)
        save_image(out / "end.png", f)
        print("end, no prompt")
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
