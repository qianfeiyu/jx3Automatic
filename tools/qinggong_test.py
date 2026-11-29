"""大轻功测试：起飞并分阶段截图，用来看上方的金色阶段字。

用法: python tools/qinggong_test.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.qinggong import task


def main() -> int:
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("没找到游戏窗口")
        return 2
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    out = Path("debug") / "qinggong"
    out.mkdir(parents=True, exist_ok=True)

    kb = Ps2Keyboard()
    kb.open()
    kb.double_tap("w")
    kb.key_down("w")
    time.sleep(0.3)
    kb.press("space", hold_ms=150)
    time.sleep(0.15)
    kb.press("space", hold_ms=150)

    t = 0.0
    for i, delay in enumerate((0.55, 0.45, 0.8, 1.2, 1.2)):
        t += delay
        time.sleep(delay)
        shot = grab_window(info)
        save_image(out / f"flight_{t:.1f}s.png", shot)
        print(f"shot flight_{t:.1f}s.png")
    kb.key_up("w")
    kb.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
