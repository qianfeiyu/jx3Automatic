"""实机小工具：读当前坐标和段位，算「还差多少高度」，给出按键建议。

只读屏幕、不按键——用来验证「感知 → 决策」这条链路通不通。

    python tools/flight_advise.py --target-height 1220 --seconds 20
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.planner import load_table, plan_line  # noqa: E402
from jx3auto.features.flight.stage import StageReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target-height", type=float, default=0.0, help="目标高度（米），0=当前+10")
    parser.add_argument("--seconds", type=float, default=15.0)
    parser.add_argument("--interval", type=float, default=0.6)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    table = load_table()
    reader = StageReader(
        ROOT / "templates" / "flight" / "stage",
        region=(1140, 392, 1560, 445),
        allow_ocr=True,
        ocr_scale=6.0,
    )

    target = args.target_height
    deadline = time.time() + args.seconds
    last = None
    while time.time() < deadline:
        frame = grab_window(info)
        coord = read_coords(frame)
        stage_info = reader.read(frame)
        if coord is None:
            print("读不到坐标")
            time.sleep(args.interval)
            continue
        height = coord.z / 1000.0
        if target <= 0:
            target = height + 10
        error = target - height
        line = plan_line(table, error, int(stage_info.stage), int(stage_info.seg))
        key = (round(height, 1), stage_info.stage, stage_info.seg, line)
        if key != last:
            print(
                f"高度 {height:.1f} / 目标 {target:.0f}（差 {error:+.1f} 米）"
                f" · {stage_info.raw or '段位未知'} → {line}"
            )
            last = key
        time.sleep(args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
