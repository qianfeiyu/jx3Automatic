#!/usr/bin/env python
"""把角色当前位置记成目标点（data/quest_targets.json）。

用法：
    python tools/add_target.py --name 积雪-刷新点3
    python tools/add_target.py --name 积雪-刷新点3 --note "清扫积雪刷新点"

为什么要这个工具：像「清扫积雪」这种 7~8 个随机刷新点的任务，需要一次性把点踩全，
现场边读边记最省事——手抄坐标容易抄错一位。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TARGETS = ROOT / "data" / "quest_targets.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="记录当前坐标为命名目标点")
    parser.add_argument("--name", required=True, help="目标点名字（如 积雪-刷新点3）")
    parser.add_argument("--note", default="", help="备注")
    parser.add_argument("--overwrite", action="store_true", help="同名点已存在时覆盖")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.coords import read_coords, reset_coord_reader

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)

    coord = None
    for _ in range(6):
        reset_coord_reader()
        time.sleep(0.3)
        coord = read_coords(grab_window(info))
        if coord is not None:
            break
    if coord is None:
        print("读不到坐标")
        return 3

    data = json.loads(TARGETS.read_text(encoding="utf-8"))
    targets = data.setdefault("targets", {})
    if args.name in targets and not args.overwrite:
        old = targets[args.name]
        print(f"「{args.name}」已存在：({old.get('x')}, {old.get('y')})，要覆盖加 --overwrite")
        return 2

    targets[args.name] = {
        "x": round(coord.x, 1),
        "y": round(coord.y, 1),
        "z": round(coord.z, 1),
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": args.note,
    }
    TARGETS.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"已记录「{args.name}」：({coord.x:.0f}, {coord.y:.0f}, {coord.z:.0f})")
    print(f"目标点总数：{len(targets)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
