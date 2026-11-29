"""用「走一步看坐标怎么变」反推当前朝向，进而算出该转多少度。

为什么这么做：
  路引距离文字是固定 HUD（正对/背对都在屏幕中间偏下），不能用来判断朝向。
  但坐标一直能读（68%），所以让它走一小段，用位移方向当作「当前朝向」。

用法：
    python tools/heading_test.py --target 纯阳日常-柒柒 --go
"""

from __future__ import annotations

import argparse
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
from jx3auto.features.flight.targets import load as load_targets  # noqa: E402


def median_coord(frame_fn, samples: int = 5):
    """连读几帧取中位数——单帧可能漏位。"""
    values = []
    for _ in range(samples):
        coord = read_coords(frame_fn())
        if coord is not None:
            values.append((coord.x, coord.y, coord.z))
        time.sleep(0.15)
    if not values:
        return None
    def robust(seq):
        """去掉离中位数太远的值（漏位会读出 10 倍偏差），再取中位。"""
        ordered = sorted(seq)
        mid = ordered[len(ordered) // 2]
        keep = [v for v in ordered if abs(v - mid) <= mid * 0.05 + 500]
        return keep[len(keep) // 2]

    return robust([v[0] for v in values]), robust([v[1] for v in values]), robust([v[2] for v in values])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--go", action="store_true")
    parser.add_argument("--walk", type=float, default=0.9, help="走多久来测朝向（秒）")
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    data = load_targets()
    target = data.get("targets", {}).get(args.target)
    if not target:
        print("目标点表里没有这个点")
        return 1

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    keys = KeyClient() if args.go else None

    def frame():
        return grab_window(info)

    for round_index in range(1, args.rounds + 1):
        start = median_coord(frame)
        if start is None:
            print("读不到坐标，先确认坐标显示开着")
            return 2

        # 走一小段
        if keys is not None:
            keys.key_down("w")
            time.sleep(args.walk)
            keys.key_up("w")
            time.sleep(0.35)
        else:
            time.sleep(args.walk)

        end = median_coord(frame)
        if end is None:
            print("走完读不到坐标")
            return 3

        move = (end[0] - start[0], end[1] - start[1])
        distance_moved = math.hypot(*move)
        to_target = (target["x"] - end[0], target["y"] - end[1])
        distance_target = math.hypot(*to_target)

        if distance_moved < 20:
            print(f"第 {round_index} 轮：几乎没动（{distance_moved:.0f}），可能卡住了")
            continue

        # 两个向量的夹角（带符号：正值=目标在右）
        cross = move[0] * to_target[1] - move[1] * to_target[0]
        dot = move[0] * to_target[0] + move[1] * to_target[1]
        angle = math.degrees(math.atan2(cross, dot))
        print(
            f"第 {round_index} 轮：位移 {distance_moved:.0f}（{move[0]:+.0f},{move[1]:+.0f}）"
            f" 距目标 {distance_target:.0f} → 需转 {angle:+.1f} 度"
        )

        if keys is not None and abs(angle) > 8:
            key = turn_key_for(angle)
            hold = deg_to_ms(angle)
            keys.turn_key(key, hold)
            print(f"     → 按 {key} {hold}ms")
            time.sleep(0.6)

    if keys is not None:
        keys.key_up("w")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
