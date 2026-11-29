"""把「还差多少高度」翻译成「还要按几次键」。

数据来源：models/stage_height.json（2026-11-13，5 集 324 个状态片段统计）
  一级 S4 +1.9 / S5 +2.4 / S6 -5.4
  二级 T2 +8.4 / T3 +0.5（平飞）/ T4 +6.2 / T5 -16.8

这一层只做算术和状态机，不碰屏幕也不碰键盘，所以能单测、能离线验证。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

DEFAULT_TABLE = Path(__file__).resolve().parents[3] / "models" / "stage_height.json"

# 只保留「有意义」的段位：平飞 T3 的 +0.5 米当作 0
MEANINGFUL = 1.0


class Advice(NamedTuple):
    action: str          # "press" / "shift" / "hold"
    presses: int         # 建议按几次
    reason: str
    per_press: float     # 每次预计升降多少米


def load_table(path: Path | str = DEFAULT_TABLE) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return {tuple(int(v) for v in key.split(":")): value for key, value in raw.items()}


def gain(table: dict, stage: int, seg: int) -> float:
    """某个段位按一下大概升降多少米；没有数据返回 0。"""
    row = table.get((stage, seg))
    if not row:
        return 0.0
    value = float(row["median"])
    return value if abs(value) >= MEANINGFUL else 0.0


def estimate_presses(table: dict, height_error: float, stage: int, seg: int) -> int:
    """按当前段位的单次变化，估算还要按几次。"""
    per = gain(table, stage, seg)
    if abs(per) < MEANINGFUL or height_error == 0:
        return 0
    if height_error * per <= 0:  # 方向不一致（要爬却在降），按一次也不解决
        return 1
    return max(1, round(abs(height_error) / abs(per)))


def best_segment(table: dict, stage: int, want_up: bool) -> tuple[int, float] | None:
    """同一层级里，朝需要的方向变化最大的段位。"""
    best = None
    for (s, seg), row in table.items():
        if s != stage:
            continue
        value = float(row["median"])
        if abs(value) < MEANINGFUL:
            continue
        if (value > 0) != want_up:
            continue
        if best is None or abs(value) > abs(best[1]):
            best = (seg, value)
    return best


def advise(table: dict, height_error: float, stage: int, seg: int) -> Advice:
    """给定高度差和当前段位，给出下一步动作。"""
    if abs(height_error) < 3:
        return Advice("hold", 0, "高度差不多，保持平飞", 0.0)

    per = gain(table, stage, seg)
    want_up = height_error > 0

    if abs(per) < MEANINGFUL:
        # 当前段位不动高度（比如 T3 平飞）：换到同层里朝需要方向变化最大的段
        target = best_segment(table, stage, want_up)
        if target is None:
            return Advice("press", 1, "平飞段不动高度，按一下换段", 0.0)
        target_seg, target_rate = target
        presses = 1 + estimate_presses(table, height_error, stage, target_seg)
        return Advice("press", presses, f"先按到 {target_seg} 段（每次 {target_rate:+.1f} 米）再按到位", target_rate)

    if per * height_error > 0:
        presses = estimate_presses(table, height_error, stage, seg)
        return Advice("press", presses, f"当前段位每次 {per:+.1f} 米，按 {presses} 次", per)

    # 方向相反：先按到同层里方向对的段，再按到位
    target = best_segment(table, stage, want_up)
    if target is not None:
        target_seg, target_rate = target
        presses = 1 + estimate_presses(table, height_error, stage, target_seg)
        return Advice(
            "press",
            presses,
            f"当前段位 {per:+.1f} 米方向不对，按到 {target_seg} 段（每次 {target_rate:+.1f} 米）",
            target_rate,
        )
    return Advice("press", 1, f"当前段位 {per:+.1f} 米方向不对，先按一下换段", per)


def plan_line(table: dict, height_error: float, stage: int, seg: int) -> str:
    advice = advise(table, height_error, stage, seg)
    if advice.action == "hold":
        return "保持平飞（不用按）"
    if advice.action == "shift":
        return f"按 Shift 进二级（{advice.reason}）"
    return f"按 {advice.presses} 次空格：{advice.reason}"


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="按高度差给出按键建议")
    parser.add_argument("--height-error", type=float, default=12.0, help="目标高度 - 当前高度（米）")
    parser.add_argument("--stage", type=int, default=1)
    parser.add_argument("--seg", type=int, default=5)
    parser.add_argument("--table", default=str(DEFAULT_TABLE))
    args = parser.parse_args(argv)

    table = load_table(args.table)
    print(plan_line(table, args.height_error, args.stage, args.seg))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
