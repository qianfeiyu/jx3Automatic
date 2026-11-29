"""按住左键拖一下鼠标：只转视角，不改变角色朝向。

用法: python tools/look_once.py -1600   # 向左看 1600px（约 180°，游戏中会打折）
      python tools/look_once.py 800     # 向右看
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.window import ensure_foreground, find_window


def main() -> int:
    dx = int(sys.argv[1]) if len(sys.argv) > 1 else -1600
    dy = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("没找到游戏窗口")
        return 2
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    with InterceptionMouse() as mouse:
        mouse.left_drag(dx, dy)
    print(f"looked dx={dx} dy={dy}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
