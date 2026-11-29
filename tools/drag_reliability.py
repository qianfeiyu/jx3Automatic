"""测试右键拖动的可靠性：连续 3 次各 300px，每次截图。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.window import ensure_foreground, find_window

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "dragtest"; out.mkdir(parents=True, exist_ok=True)
    save_image(out / "d0.png", grab_window(info)); print("shot d0")
    with InterceptionMouse() as m:
        for i in range(3):
            m.right_drag(dx=300, steps=20, step_ms=20)
            time.sleep(0.7)
            save_image(out / f"d{i+1}.png", grab_window(info)); print(f"shot d{i+1}")
    return 0

raise SystemExit(main())
