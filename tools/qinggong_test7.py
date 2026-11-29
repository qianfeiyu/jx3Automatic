"""大轻功二级循环测试：鹤意四段再按空格是否回一段。"""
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
    out = Path("debug") / "qinggong2"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    kb.double_tap("w"); kb.key_down("w")
    time.sleep(0.35)
    kb.press("space", hold_ms=150); time.sleep(0.4)
    kb.press("space", hold_ms=150); time.sleep(0.35)
    kb.press("shift", hold_ms=150); time.sleep(0.4)
    for i in range(3):
        kb.press("space", hold_ms=150); time.sleep(0.5)
    save_image(out / "l4.png", grab_window(info)); print("shot l4.png (四段)")
    kb.press("space", hold_ms=150); time.sleep(0.6)
    save_image(out / "l5_loop.png", grab_window(info)); print("shot l5_loop.png")
    kb.key_up("w"); kb.close()
    return 0

raise SystemExit(main())
