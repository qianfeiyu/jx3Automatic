"""大轻功二级（鹤意）测试：一段→Shift→鹤意一段，再空格进二/三/四段，Shift 降落。"""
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
    kb.press("space", hold_ms=150)
    time.sleep(0.4)
    kb.press("space", hold_ms=150)
    time.sleep(0.35)
    kb.press("shift", hold_ms=150)
    time.sleep(0.5)
    save_image(out / "h1.png", grab_window(info)); print("shot h1.png (鹤意一段)")
    for i in range(2, 5):
        kb.press("space", hold_ms=150)
        time.sleep(0.5)
        save_image(out / f"h{i}.png", grab_window(info)); print(f"shot h{i}.png")
    kb.press("shift", hold_ms=150)
    time.sleep(0.8)
    save_image(out / "h_drop.png", grab_window(info)); print("shot h_drop.png")
    kb.key_up("w"); kb.close()
    return 0

raise SystemExit(main())
