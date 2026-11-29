"""标定「小地图罗盘角 ↔ 世界坐标轴」的对应关系。

做法：读一次朝向角（小地图箭头），往前走一小段，看坐标怎么变；
位移方向就是「当前朝向在世界坐标里的方向」，两者的差就是固定旋转量。

结果存 models/compass.json：compass = (world_angle + offset) % 360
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
from jx3auto.features.flight.minimap import MinimapArrow  # noqa: E402

OUT = ROOT / "models" / "compass.json"


def median_coord(frame_fn, samples: int = 5):
    values = []
    for _ in range(samples):
        coord = read_coords(frame_fn())
        if coord is not None:
            values.append((coord.x, coord.y))
        time.sleep(0.12)
    if not values:
        return None
    xs = sorted(v[0] for v in values)
    ys = sorted(v[1] for v in values)
    return xs[len(xs) // 2], ys[len(ys) // 2]


def main() -> int:
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    arrow = MinimapArrow()

    def frame():
        keys.ping() if False else None
        return grab_window(info)

    samples = []
    for round_index in range(3):
        heading = arrow.angle(grab_window(info))
        if heading is None:
            print("读不到箭头")
            return 3
        start = median_coord(frame)
        if start is None:
            print("读不到坐标")
            return 4
        keys.key_down("w")
        time.sleep(0.9)
        keys.key_up("w")
        time.sleep(0.4)
        end = median_coord(frame)
        if end is None:
            print("走完读不到坐标")
            return 5

        dx, dy = end[0] - start[0], end[1] - start[1]
        moved = math.hypot(dx, dy)
        if moved < 30:
            print(f"第 {round_index + 1} 轮几乎没动（{moved:.0f}），跳过")
            continue
        world_angle = math.degrees(math.atan2(dy, dx))  # 数学角：+x 为 0，逆时针
        offset = (heading[0] - world_angle) % 360
        print(
            f"第 {round_index + 1} 轮：朝向 {heading[0]:+7.1f} · 位移 ({dx:+.0f},{dy:+.0f}) "
            f"世界角 {world_angle:+7.1f} → 偏移 {offset:.1f}"
        )
        samples.append({"heading": heading[0], "dx": dx, "dy": dy, "world_angle": world_angle, "offset": offset})

    if not samples:
        print("没有有效样本")
        return 6
    # 偏移取圆周中位数（简单起见用第一个样本，多轮只用来核对一致性）
    offsets = [s["offset"] for s in samples]
    spread = max(offsets) - min(offsets)
    print(f"\n偏移样本 {[round(o, 1) for o in offsets]}  离散度 {spread:.1f} 度")
    if spread > 25:
        print("⚠ 离散度过大：可能走动方向≠朝向，或坐标有跳变，先别用")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps({"offset": offsets[0], "samples": samples}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"已写 {OUT}（offset = {offsets[0]:.1f}）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
