"""朝向测量与定向：靠「走一小步看坐标怎么变」得到真实朝向，再转到指定方位。

为什么用走路而不是小地图箭头：
  小地图箭头读角度一直在和噪声搏斗（形状随角度退化、位置还会漂）；
  而「走一步 → 坐标变化方向」实测三轮误差只有 0.7 度（2026-11-19 标定）。

代价：测一次朝向要在原地走约 0.9 秒。起飞前测一次就够，飞行中靠坐标进度判断。
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for  # noqa: E402

COMPASS = ROOT / "models" / "compass.json"
WALK_SECONDS = 0.9
TOLERANCE = 8.0


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def compass_offset() -> float:
    data = json.loads(COMPASS.read_text(encoding="utf-8"))
    return float(data["offset"])


def median_coord(grab, samples: int = 5):
    values = []
    for _ in range(samples):
        coord = read_coords(grab())
        if coord is not None:
            values.append((coord.x, coord.y))
        time.sleep(0.1)
    if not values:
        return None

    def robust(seq):
        ordered = sorted(seq)
        mid = ordered[len(ordered) // 2]
        keep = [v for v in ordered if abs(v - mid) <= mid * 0.05 + 500]
        return keep[len(keep) // 2]

    return robust([v[0] for v in values]), robust([v[1] for v in values])


def measure_heading(grab, keys: KeyClient) -> tuple[float, float] | None:
    """走一小步，返回 (罗盘朝向, 位移长度)。"""
    start = median_coord(grab)
    if start is None:
        return None
    keys.key_down("w")
    time.sleep(WALK_SECONDS)
    keys.key_up("w")
    time.sleep(0.35)
    end = median_coord(grab)
    if end is None:
        return None
    dx, dy = end[0] - start[0], end[1] - start[1]
    moved = math.hypot(dx, dy)
    if moved < 30:
        return None
    world = math.degrees(math.atan2(dy, dx))
    return (world + compass_offset()) % 360.0, moved


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--compass", type=float, default=None, help="要转向的罗盘方位；省略则只测量")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2

    def grab():
        return grab_window(info)

    got = measure_heading(grab, keys)
    if got is None:
        print("测不出朝向（走不动或读不到坐标）")
        return 3
    heading, moved = got
    print(f"当前朝向 {heading:.1f} 度（位移 {moved:.0f}）")
    if args.compass is None:
        return 0

    for round_index in range(1, args.rounds + 1):
        diff = normalize(args.compass - heading)
        print(f"  第 {round_index} 轮：朝向 {heading:.1f} 差 {diff:+.1f}")
        if abs(diff) <= TOLERANCE:
            print("已对准")
            return 0
        keys.turn_key(turn_key_for(diff), deg_to_ms(diff))
        time.sleep(0.6)
        got = measure_heading(grab, keys)
        if got is None:
            print("  测不出朝向")
            return 4
        heading = got[0]
    print("轮次用尽")
    return 5


if __name__ == "__main__":
    raise SystemExit(main())
