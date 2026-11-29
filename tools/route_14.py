"""用 1.4 秒第二次空格跑固定航线。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.routes import fly_board_to_qiqi
from jx3auto.features.nav.distance import read_distance

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd); time.sleep(0.3)
    out = Path("debug") / "route"; out.mkdir(parents=True, exist_ok=True)
    kb = Ps2Keyboard(); kb.open()
    try:
        print("起飞前距离", read_distance(grab_window(info)))
        fly_board_to_qiqi(kb, space2_ms=1200)
        time.sleep(1.2)
        mid = grab_window(info); save_image(out / "r14_mid.png", mid)
        time.sleep(2.5)
        f1 = grab_window(info); save_image(out / "r14_after.png", f1)
        print("落地后距离", read_distance(f1))
    finally:
        kb.close()
    return 0

raise SystemExit(main())
