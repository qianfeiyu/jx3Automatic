"""站定后记录目标点：多采几次取中位，并报告离散度。"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.targets import record_target  # noqa: E402


def main(argv: list[str]) -> int:
    if not argv:
        print("用法: python tools/target_sample.py <名字> [采样次数]")
        return 1
    name = argv[0]
    count = int(argv[1]) if len(argv) > 1 else 12

    import os

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.5)

    values: list[tuple[int, int, int]] = []
    for _ in range(count):
        coord = read_coords(grab_window(info))
        if coord is not None:
            values.append((round(coord.x), round(coord.y), round(coord.z)))
        time.sleep(0.25)

    if not values:
        print("一个坐标都没读到，先确认坐标显示开着")
        return 2
    xs = [v[0] for v in values]
    ys = [v[1] for v in values]
    zs = [v[2] for v in values]
    print(f"采样 {len(values)}/{count}：")
    for v in values:
        print("  ", v)
    print(f"离散度 x={max(xs) - min(xs)} y={max(ys) - min(ys)} z={max(zs) - min(zs)}")
    median = (statistics.median(xs), statistics.median(ys), statistics.median(zs))
    entry = record_target(name, median)
    print(f"已记录「{name}」= {mean_text(median)}")
    print(entry)
    return 0


def mean_text(median: tuple[float, float, float]) -> str:
    return f"({median[0]:.0f}, {median[1]:.0f}, {median[2]:.0f})"


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
