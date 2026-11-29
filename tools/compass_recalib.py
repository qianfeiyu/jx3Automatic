"""重新标定「世界坐标轴 → 罗盘方位」的偏移。

上次用的是「走路反推朝向」当基准，但那个在复杂地形会被障碍带偏，导致导航走反。
这次用**小地图箭头**（已验证稳定）当朝向基准：走一步，比对位移方向与箭头朝向。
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

from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.flight.coords import read_coords_robust  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402

COMPASS = ROOT / "models" / "compass.json"


def main() -> int:
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    reader = MinimapHeading()
    data = json.loads(COMPASS.read_text(encoding="utf-8"))
    arrow_to_compass = float(data["arrow_offset"])

    def grab():
        return grab_window(info)

    def heading() -> float | None:
        reader._last = None
        got = reader.angle(grab())
        return None if got is None else (got + arrow_to_compass) % 360.0

    def pos():
        c = read_coords_robust(grab)
        return None if c is None else (c.x, c.y)

    offsets = []
    for round_index in range(1, 5):
        h = heading()
        a = pos()
        if h is None or a is None:
            print(f"  第 {round_index} 轮：读数失败")
            continue
        keys.key_down("w")
        time.sleep(1.0)
        keys.key_up("w")
        time.sleep(0.3)
        b = pos()
        if b is None:
            print(f"  第 {round_index} 轮：走完读不到坐标")
            continue
        dx, dy = b[0] - a[0], b[1] - a[1]
        moved = math.hypot(dx, dy)
        if moved < 80:
            print(f"  第 {round_index} 轮：只动了 {moved:.0f}，跳过（可能被挡）")
            continue
        world = math.degrees(math.atan2(dy, dx))
        offset = (h - world) % 360.0
        offsets.append(offset)
        print(f"  第 {round_index} 轮：朝向 {h:.0f} 位移 ({dx:+.0f},{dy:+.0f}) 世界角 {world:.0f} → 偏移 {offset:.1f}")

    if len(offsets) < 2:
        print("有效样本不足")
        return 3
    spread = max(offsets) - min(offsets)
    offsets.sort()
    median = offsets[len(offsets) // 2]
    print(f"\n偏移样本 {[round(o,1) for o in offsets]} 离散 {spread:.1f} 度 → 取中位 {median:.1f}")
    if spread > 25:
        print("⚠ 离散度过大，这次别覆盖旧值")
        return 4
    data["offset"] = median
    data["offset_note"] = f"世界角→罗盘 偏移（2026-11-20 用箭头朝向重新标定，离散 {spread:.1f} 度）"
    COMPASS.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已更新 {COMPASS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
