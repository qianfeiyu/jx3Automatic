"""双击W → 0.3s 空格 → 1.7s 空格 → W 再保持0.5s 松开（两次空格）。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.distance import read_distance

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "route"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    try:
        print("起飞前距离", read_distance(grab_window(info)))
        kb.double_tap("w")
        kb.key_down("w")
        time.sleep(0.30)
        kb.press("space", hold_ms=150)
        time.sleep(1.05)
        kb.press("space", hold_ms=150)
        time.sleep(0.5)
        kb.key_up("w")
        time.sleep(1.5)
        mid = grab_window(info); save_image(out / "mid.png", mid)
        print("飞行中距离", read_distance(mid))
        time.sleep(2.0)
        f1 = grab_window(info); save_image(out / "after.png", f1)
        print("落地后距离", read_distance(f1))
    finally:
        kb.close()
    return 0

raise SystemExit(main())
