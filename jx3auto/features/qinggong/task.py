"""纯阳大轻功：起飞与分段。

一级（逍遥游）：实测 2026-11-01 验证（金色阶段字确认）
  S1 双击 W（疾跑段，全程 W 按住）
  S2 空格（纵跃段，大跳）  ← 150ms 才认，40ms 不认
  S3 空格（逍遥游·一段）   ← 与 S2 间隔 ~400ms
  S4 空格（二段）
  S5 空格（三段）
  S6 空格（四段，斜向下降）
一段时按 Shift → 逍遥游·鹤意·一段（二级）。

二级（鹤意）：实测 2026-11-01 验证
  T1 鹤意·一段（从一级一段 Shift 进入）
  T2 空格（二段）
  T3 空格（三段，平飞）
  T4 空格（四段，大提升）
  T1 空格（四段再按空格回到一段，循环）
  T5 Shift（大幅降落）

用法（CLI）：
  python -m jx3auto qinggong --takeoff          # 双击W→300ms→空格→90ms→空格→按住W 1s
  python -m jx3auto qinggong --space 2          # 继续按 2 次空格（进下一段）
  python -m jx3auto qinggong --shift            # 切二级
"""

from __future__ import annotations

import time

from jx3auto.core.ps2 import Ps2Keyboard


def takeoff(
    kb: Ps2Keyboard,
    *,
    run_ms: int = 300,
    jump_gap_ms: int = 350,
    hold_run_ms: int = 1000,
) -> None:
    """起飞：双击 W → 按住 W 跑 → 空格 → 空格。

    run_ms 是双击 W 到第一次空格的间隔；jump_gap_ms 是两次空格的间隔；
    hold_run_ms 是第二次空格后继续按住 W 的时长（全程 W 都保持按下，不然会落地）。
    """
    kb.double_tap("w")
    kb.key_down("w")
    time.sleep(max(0, run_ms) / 1000.0)
    kb.press("space", hold_ms=150)
    time.sleep(max(0, jump_gap_ms) / 1000.0)
    kb.press("space", hold_ms=150)
    time.sleep(max(0, hold_run_ms) / 1000.0)
    kb.key_up("w")


def advance(kb: Ps2Keyboard, times: int = 1, gap_ms: int = 350) -> None:
    """继续按空格进下一段。"""
    for i in range(max(0, int(times))):
        if i:
            time.sleep(max(0, gap_ms) / 1000.0)
        kb.press("space", hold_ms=150)


def shift_level(kb: Ps2Keyboard) -> None:
    """按 Shift 切二级（鹤意）。"""
    kb.press("shift", hold_ms=60)


def glide(kb: Ps2Keyboard, hold_ms: int = 1000) -> None:
    """按住 W 平飞一段时间。"""
    kb.key_down("w")
    time.sleep(max(0, hold_ms) / 1000.0)
    kb.key_up("w")
