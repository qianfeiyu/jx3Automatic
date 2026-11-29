"""量罗盘读数的系统偏差：对齐后走一小段，用实际位移方向当真值。

原理：角色朝哪走，位移方向就是真实朝向。读数的偏差 = 实际位移方位 − 箭头读数。
如果四个方位的偏差一致（符号和大小都接近），就是 arrow_offset 有固定误差，
直接修 models/compass.json 的 arrow_offset；如果是正负乱跳，那是转弯抖动，另说。

用法（游戏在世界、按键服务在跑）：
  python tools/align_bias.py
  python tools/align_bias.py --bearings 0,90,180,270 --walk 0.8
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.align import align_bearing  # noqa: E402
from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.flight.coords import read_coords_robust  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bearings", default="0,90,180,270", help="要测的方位，逗号分隔")
    parser.add_argument("--walk", type=float, default=0.8, help="每段走多久（秒）")
    parser.add_argument("--tol", type=float, default=4.0)
    parser.add_argument("--rounds", type=int, default=10)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    compass = json.loads((ROOT / "models" / "compass.json").read_text(encoding="utf-8"))
    arrow_offset = float(compass["arrow_offset"])

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd, timeout_s=1.0)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2

    reader = MinimapHeading()

    def grab():
        ensure_foreground(info.hwnd, timeout_s=0.6)
        return grab_window(info)

    def heading():
        values = []
        for _ in range(3):
            got = reader.angle(grab(), max_jump=180.0)
            if got is not None:
                values.append(got)
            time.sleep(0.04)
        if not values:
            return None
        values.sort()
        return (values[len(values) // 2] + arrow_offset) % 360.0

    rows = []
    for bearing in [float(v) for v in args.bearings.split(",")]:
        ok, diff, _history = align_bearing(bearing, heading, keys, tol=args.tol, rounds=args.rounds)
        aligned_heading = heading()
        before = read_coords_robust(grab)
        if aligned_heading is None or before is None:
            print(f"  方位 {bearing:.0f}°：读数失败，跳过")
            continue
        keys.key_down("w")
        time.sleep(args.walk)
        keys.key_up("w")
        time.sleep(0.5)
        after = read_coords_robust(grab)
        if after is None:
            print(f"  方位 {bearing:.0f}°：走完读不到坐标，跳过")
            continue
        dx, dy = after.x - before.x, after.y - before.y
        moved = math.hypot(dx, dy)
        if moved < 150:
            print(f"  方位 {bearing:.0f}°：只移动 {moved:.0f} 单位（被挡住？），跳过")
            continue
        actual = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
        bias = normalize(actual - aligned_heading)
        rows.append({"bearing": bearing, "heading": round(aligned_heading, 1),
                     "actual": round(actual, 1), "bias": round(bias, 1), "moved": round(moved, 0)})
        print(
            f"  方位 {bearing:5.0f}° → 对齐后读数 {aligned_heading:6.1f}° 实际走向 {actual:6.1f}°"
            f"  偏差 {bias:+6.1f}°  （走了 {moved:.0f} 单位，对齐差 {diff:+.1f}°）"
        )

    if not rows:
        print("没测到有效样本")
        return 3
    biases = [r["bias"] for r in rows]
    print(f"\n偏差样本 {biases}")
    print(f"中位 {statistics.median(biases):+.1f}°  均值 {statistics.fmean(biases):+.1f}°  极差 {max(biases) - min(biases):.1f}°")
    if len(biases) >= 3 and max(biases) - min(biases) < 12:
        suggestion = round(statistics.median(biases), 1)
        print(f"→ 像固定偏移：把 compass.json 的 arrow_offset 从 {arrow_offset} 改成 {round(arrow_offset + suggestion, 1)}")
    else:
        print("→ 正负不集中，更像是转弯抖动，不要改 arrow_offset")
    out = ROOT / "debug" / "align_bias.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("已写入", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
