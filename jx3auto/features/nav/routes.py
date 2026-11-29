"""固定航线（起点终点固定，参数写死）。

航线 1：活动任务板 → 柒柒（纯阳·镇岳宫前）
  实测时间轴（从按住 W 算起）：
    双击W → 按住W
    +0.30s 空格(150ms)
    +1.20s 空格(150ms)
    +0.50s 松W
  落在柒柒身旁（约 2~6 尺），出现「柒柒【F】」提示后按 F 交互。
"""

from __future__ import annotations

import time

from jx3auto.core.ps2 import Ps2Keyboard


def fly_board_to_qiqi(kb: Ps2Keyboard, *, space1_ms: int = 300, space2_ms: int = 1200,
                      tail_ms: int = 500) -> None:
    """活动任务板 → 柒柒 的固定轻功航线。"""
    kb.double_tap("w")
    kb.key_down("w")
    time.sleep(space1_ms / 1000.0)
    kb.press("space", hold_ms=150)
    gap = max(0, space2_ms - space1_ms - 150) / 1000.0
    time.sleep(gap)
    kb.press("space", hold_ms=150)
    time.sleep(tail_ms / 1000.0)
    kb.key_up("w")
