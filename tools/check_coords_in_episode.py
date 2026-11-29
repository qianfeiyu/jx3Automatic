"""检查某一集条带里坐标行是否可读（诊断用）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.coord_screen import ScreenCoordReader  # noqa: E402


def main(argv: list[str]) -> int:
    episode = Path(argv[0])
    frames = [
        json.loads(line)
        for line in (episode / "frames.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    strips = [row for row in frames if row.get("strip")]
    print(f"{episode.name}: 条带 {len(strips)} 张")

    reader = ScreenCoordReader(None, scale=3.0)
    hits = 0
    checked = 0
    for row in strips[::20]:
        image = cv2.imdecode(
            np.fromfile(str(episode / "strips" / row["strip"]), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            continue
        checked += 1
        coord = reader.read(image)
        if coord is not None:
            hits += 1
            if hits <= 5:
                print(f"  {row['strip']} -> {round(coord.x)},{round(coord.y)},{round(coord.z)}")
    print(f"抽样 {checked} 张，命中 {hits}（{hits / max(checked, 1):.0%}）")

    # 存一张坐标区域截图，方便肉眼看
    if strips:
        first = strips[len(strips) // 2]
        image = cv2.imdecode(
            np.fromfile(str(episode / "strips" / first["strip"]), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        crop = image[230:340, 2100:2560]
        out = ROOT / "debug" / f"coord_check_{episode.name}.png"
        cv2.imwrite(str(out), cv2.resize(crop, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC))
        print("坐标区域截图:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
