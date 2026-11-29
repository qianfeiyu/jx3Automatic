"""从录制好的条带（strips）里补出坐标轨迹。

为什么需要它：录制器的后台 OCR 线程拿到的坐标一直是 None（线程里跑识别有问题），
但每帧的「顶部条带」是按原分辨率存下来的，而坐标文字就在 y≈270 那一行——
所以可以离线把坐标补回来，不必重录。

用法：
  python tools/backfill_coords.py --route data/flights/route_xxx
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from jx3auto.features.flight.coord_screen import reader_from_config  # noqa: E402
from jx3auto.features.flight.coords import _flight_cfg  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--route", required=True)
    parser.add_argument("--every", type=int, default=2, help="每几帧识别一次")
    args = parser.parse_args()

    route = ROOT / args.route if not Path(args.route).is_absolute() else Path(args.route)
    frames_path = route / "frames.jsonl"
    strips_dir = route / "strips"
    if not frames_path.exists() or not strips_dir.is_dir():
        print("这个目录没有 frames.jsonl 或 strips/")
        return 2

    frames = []
    for line in frames_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            frames.append(json.loads(line))

    reader = reader_from_config(_flight_cfg())
    rows: list[dict] = []
    missing = 0
    for index, row in enumerate(frames):
        if index % max(1, args.every):
            continue
        strip = strips_dir / str(row.get("strip", ""))
        image = cv2.imread(str(strip))
        if image is None:
            continue
        # 条带只有顶部 480 行，坐标行在 y≈255~295，正好在里面
        coord = reader.read(image)
        if index % 50 == 0:
            print(f"  {index}/{len(frames)} 帧…已补 {len(rows)} 条", flush=True)
        if coord is None:
            missing += 1
            continue
        rows.append({"x": coord.x, "y": coord.y, "z": coord.z, "ts": round(float(row["ts"]), 3)})

    out = route / "coords.jsonl"
    out.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    print(f"补出 {len(rows)} 条坐标（{len(frames)} 帧里失败 {missing} 帧）→ {out}")
    if rows:
        print(f"  起点 ({rows[0]['x']:.0f}, {rows[0]['y']:.0f}) → 终点 ({rows[-1]['x']:.0f}, {rows[-1]['y']:.0f})")
    return 0 if rows else 3


if __name__ == "__main__":
    raise SystemExit(main())
