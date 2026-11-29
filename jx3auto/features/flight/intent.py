"""飞行意图：给定目标点，决定「爬升 / 平飞 / 下降」。

为什么不用「进不进二级」当决策维度（2026-11-11 与主人的讨论）：
二级是手段，不是目的。真正要回答的是「还需不需要爬高」「该不该进入平飞」，
这两个问题只依赖两样东西——目标位置和当前坐标，而坐标我们每 0.1 秒就有。

纯阳轻功的对应关系（来自示教总结）：
  一级 S1 疾跑 → S2 大跳 → S3/S4/S5 小爬升 → S6 斜向下降
  S3/S4/S5 按 Shift 进二级（鹤意）→ T1/T2 上升缓降 → T3 平飞缓降 → T4 大提升 → T5 大幅降落
所以：爬升 = 空格推进一级段位，必要时 Shift 进二级；平飞 = 停在 T3；
下降/落地 = S6 或 T5。
"""

from __future__ import annotations

from enum import Enum
from typing import NamedTuple


class Mode(str, Enum):
    CLIMB = "climb"      # 还需要爬高
    LEVEL = "level"      # 高度够了，平飞过去
    DESCEND = "descend"  # 比目标高，往下走
    LAND = "land"        # 到目标附近，准备落


class Decision(NamedTuple):
    mode: Mode
    height_error: float   # 目标高度 - 当前高度（正数=要爬）
    distance: float       # 到目标的水平距离
    want_tier2: bool      # 是否值得进二级（爬升用）


# 判定参数（单位都是游戏坐标：水平=尺，高度=米；1 米 = 1000 个坐标单位）
HEIGHT_TOLERANCE = 6.0     # 高度差在这个范围内算「够了」
ARRIVE_RADIUS = 80.0       # 水平距离小于这个值算「到地方了」
BIG_CLIMB = 20.0           # 需要爬超过这么多米，才值得进二级


def decide(
    current: tuple[float, float, float],
    target: tuple[float, float, float],
    *,
    height_tolerance: float = HEIGHT_TOLERANCE,
    arrive_radius: float = ARRIVE_RADIUS,
    big_climb: float = BIG_CLIMB,
) -> Decision:
    """current/target 都是 (x, y, z)，x/y 用坐标原单位，z 用米。"""
    dx = target[0] - current[0]
    dy = target[1] - current[1]
    distance = (dx * dx + dy * dy) ** 0.5
    height_error = target[2] - current[2]

    if distance <= arrive_radius and abs(height_error) <= height_tolerance * 2:
        mode = Mode.LAND
    elif height_error > height_tolerance:
        mode = Mode.CLIMB
    elif height_error < -height_tolerance:
        mode = Mode.DESCEND
    else:
        mode = Mode.LEVEL

    want_tier2 = mode is Mode.CLIMB and height_error >= big_climb
    return Decision(mode=mode, height_error=round(height_error, 1), distance=round(distance, 0), want_tier2=want_tier2)


def check_episode(episode, *, horizon: float = 0.6, min_rate: float = 1.0) -> dict:
    """拿真实落点当目标，回放坐标，看「判定的模式」和「真人实际在爬/降」合不合。

    episode: 目录（含 coords.jsonl）。返回一致率与各模式的样本数。
    """
    import json
    from pathlib import Path

    episode = Path(episode)
    path = episode / "coords.jsonl"
    if not path.exists():
        return {}
    rows = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if len(rows) < 10:
        return {}

    from jx3auto.features.flight.coords import filter_jumps

    rows = filter_jumps(rows)
    if len(rows) < 10:
        return {}

    def point(row):
        return (float(row["x"]), float(row["y"]), float(row["z"]) / 1000.0)

    target = point(rows[-1])
    counts: dict[str, int] = {}
    agree = total = 0
    for index, row in enumerate(rows[:-2]):
        here = point(row)
        decision = decide(here, target)
        if decision.mode is Mode.LAND:
            continue
        # 真人接下来 0.6 秒的高度变化率
        later = next((r for r in rows[index + 1 :] if float(r["ts"]) - float(row["ts"]) >= horizon), None)
        if later is None:
            break
        dt = float(later["ts"]) - float(row["ts"])
        rate = (point(later)[2] - here[2]) / dt
        actual = Mode.CLIMB if rate > min_rate else Mode.DESCEND if rate < -min_rate else Mode.LEVEL
        counts[decision.mode.value] = counts.get(decision.mode.value, 0) + 1
        total += 1
        agree += int(actual is decision.mode)

    return {
        "episode": episode.name,
        "samples": total,
        "agree": round(agree / total, 3) if total else None,
        "modes": counts,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="检查意图判定与真人高度变化是否一致")
    parser.add_argument("--data", default="data/flights")
    args = parser.parse_args(argv)

    episodes = sorted(p for p in Path(args.data).glob("*") if (p / "coords.jsonl").exists())
    total = agree = 0
    for episode in episodes:
        report = check_episode(episode)
        if not report or not report["samples"]:
            continue
        total += report["samples"]
        agree += int(report["agree"] * report["samples"])
        print(report)
    print("总体一致率:", round(agree / total, 3) if total else None, "样本", total)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
