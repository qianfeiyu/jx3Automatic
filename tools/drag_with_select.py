"""选中自己后右键拖动：验证选中保留 + 旋转生效。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.config import load_config  # 需要看实际 API
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.window import ensure_foreground, find_window

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "dsel"; out.mkdir(parents=True, exist_ok=True)
    save_image(out / "s0.png", grab_window(info)); print("shot s0")
    with InterceptionMouse() as m:
        for i in range(3):
            m.right_drag(dx=300, steps=20, step_ms=20)
            time.sleep(0.7)
            save_image(out / f"s{i+1}.png", grab_window(info)); print(f"shot s{i+1}")
    return 0

raise SystemExit(main())
