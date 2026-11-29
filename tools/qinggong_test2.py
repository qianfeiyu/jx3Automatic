"""大轻功测试：双击W后按多次空格，逐次截图看阶段字。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "qinggong"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    kb.double_tap("w"); kb.key_down("w")
    time.sleep(0.35)
    for i in range(4):
        kb.press("space", hold_ms=150)
        time.sleep(0.35)
        save_image(out / f"s{i}.png", grab_window(info))
        print("shot", f"s{i}.png")
    kb.key_up("w"); kb.close()
    return 0

raise SystemExit(main())
