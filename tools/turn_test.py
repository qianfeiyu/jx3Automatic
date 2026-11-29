"""测试 Interception 驱动级鼠标转向：聚焦游戏 → 截图 → 右拖 → 截图。"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import win32gui

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.core.capture import grab_window, save_image  # noqa: E402
from jx3auto.core.interception_mouse import InterceptionMouse  # noqa: E402
from jx3auto.core.window import ensure_foreground, find_window  # noqa: E402

OUT = ROOT / "debug" / "turn"


def main(argv: list[str]) -> int:
    dx = int(argv[1]) if len(argv) > 1 else 600
    OUT.mkdir(parents=True, exist_ok=True)
    info = find_window(title_contains=["剑网3"])
    focused = False
    for _ in range(15):
        ensure_foreground(info.hwnd)
        time.sleep(0.15)
        if win32gui.GetForegroundWindow() == info.hwnd:
            focused = True
            break
    print("focused:", focused)
    time.sleep(0.5)
    save_image(OUT / "before.png", grab_window(info))
    try:
        with InterceptionMouse() as mouse:
            mouse.right_drag(dx=dx)
        print("drag OK")
    except Exception as error:  # noqa: BLE001
        print(f"drag FAIL: {type(error).__name__}: {error}")
        return 1
    time.sleep(0.8)
    save_image(OUT / "after.png", grab_window(info))
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
