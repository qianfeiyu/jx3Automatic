"""记录任务目标点：站到目标旁边，跑一次，把坐标存进 quest_targets.json。

    python tools/target_record.py --name 探究竟            # 在目标点站定后执行
    python tools/target_record.py --calibrate              # 在别处执行，用路引距离标定比例尺
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.quest import MarkerDistanceReader  # noqa: E402
from jx3auto.features.flight.targets import (  # noqa: E402
    DEFAULT_PATH,
    add_calibration,
    distance_to_target,
    horizontal_distance,
    load,
    record_target,
)

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="", help="任务点的名字（记录目标坐标用）")
    parser.add_argument("--calibrate", action="store_true", help="用路引距离标定比例尺")
    parser.add_argument("--seconds", type=float, default=8.0)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    marker = MarkerDistanceReader(ROOT / "templates" / "flight" / "quest" / "marker.png")

    coords: list[tuple[float, float, float]] = []
    chi_values: list[float] = []
    deadline = time.time() + args.seconds
    while time.time() < deadline:
        frame = grab_window(info)
        coord = read_coords(frame)
        if coord is not None:
            coords.append((coord.x, coord.y, coord.z))
        distance, _box = marker.read(frame)
        if distance is not None:
            chi_values.append(distance)
        time.sleep(0.3)

    if not coords:
        print("读不到坐标，先确认坐标显示开着")
        return 1
    center = tuple(round(sum(c[i] for c in coords) / len(coords)) for i in range(3))
    print(f"坐标样本 {len(coords)} 个，取中位位置 {center}")

    if args.name:
        entry = record_target(args.name, center)
        print(f"已记录目标点 {args.name}: {entry}")

    if args.calibrate:
        data = load()
        names = list(data.get("targets", {}))
        if not names:
            print("还没有任何目标点，先把目标记下来再标定")
            return 2
        # 用离得最近的目标点来标定
        name = min(names, key=lambda n: horizontal_distance(center, (data["targets"][n]["x"], data["targets"][n]["y"], 0)))
        if not chi_values:
            print("这次没读到路引距离，标定失败（站到能看见绿菱形的地方再试）")
            return 3
        units = horizontal_distance(center, (data["targets"][name]["x"], data["targets"][name]["y"], 0))
        chi = sorted(chi_values)[len(chi_values) // 2]
        scale = add_calibration(units, chi)
        print(f"用 {name} 标定：{units:.0f} 坐标单位 = {chi:.0f} 尺 → 比例尺 {scale} 单位/尺")
        print("现在算距离：", distance_to_target(center, name))

    if not args.name and not args.calibrate:
        print("只做了读取；加 --name 记录目标点，或加 --calibrate 标定比例尺")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
