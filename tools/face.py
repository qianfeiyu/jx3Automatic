"""闭环转向：把角色转到指定罗盘方位（0=北，90=东，180=南，270=西）。

用闭环而不是开环：读当前朝向 → 算差距 → 转 → 再读 → 直到差距够小。
这样即使按键执行有抖动（实测偶发丢步/加时），最终也能到位。
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.minimap import MinimapArrow  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for  # noqa: E402

TOLERANCE = 6.0
MAX_ROUNDS = 10


def normalize(angle: float) -> float:
    """归一到 -180~180。"""
    return (angle + 180.0) % 360.0 - 180.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compass", type=float, required=True, help="目标罗盘方位（0=北 90=东 180=南 270=西）")
    parser.add_argument("--tolerance", type=float, default=TOLERANCE)
    parser.add_argument("--rounds", type=int, default=MAX_ROUNDS)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    arrow = MinimapArrow()

    def read():
        keys.ping()
        time.sleep(0.1)
        got = arrow.angle(grab_window(info))
        return None if got is None else got[0]

    print(f"目标方位 {args.compass:.0f} 度")
    for round_index in range(1, args.rounds + 1):
        heading = read()
        if heading is None:
            print("读不到箭头")
            return 3
        diff = normalize(args.compass - heading)
        print(f"  第 {round_index} 轮：当前 {heading:+7.1f} 差 {diff:+6.1f}")
        if abs(diff) <= args.tolerance:
            print(f"到位（误差 {diff:+.1f} 度）")
            return 0
        keys.turn_key(turn_key_for(diff), deg_to_ms(diff))
        time.sleep(0.6)
    print("轮次用尽仍未到位")
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
