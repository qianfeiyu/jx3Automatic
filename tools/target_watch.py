"""实时盯一个目标点：不断打印「当前坐标 → 目标」的水平距离和高度差。

用途：标定坐标单位与游戏尺的换算，或者验证导航方向对不对。

    python tools/target_watch.py --name 太极广场神行点 --seconds 90
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.targets import horizontal_distance, load  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="太极广场神行点")
    parser.add_argument("--seconds", type=float, default=90.0)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    data = load()
    target = data.get("targets", {}).get(args.name)
    if not target:
        print(f"目标点表里没有「{args.name}」，现有：{list(data.get('targets', {}))}")
        return 1
    goal = (target["x"], target["y"], target["z"])
    print(f"目标「{args.name}」= {tuple(round(v) for v in goal)}")

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    deadline = time.time() + args.seconds
    last = None
    while time.time() < deadline:
        coord = read_coords(grab_window(info))
        if coord is not None:
            here = (coord.x, coord.y, coord.z)
            distance = horizontal_distance(here, goal)
            dz = (goal[2] - here[2]) / 1000.0
            key = round(distance)
            if key != last:
                print(
                    f"[{time.strftime('%H:%M:%S')}] 距目标 {distance:7.0f} 单位"
                    f" · 高度差 {dz:+6.1f} 米 · 当前 {round(coord.x)},{round(coord.y)}"
                )
                last = key
        time.sleep(0.3)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
