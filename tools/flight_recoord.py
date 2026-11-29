"""从已录的条带里重新抽取坐标，修复坐标记录不准的 episode。

用途：坐标那一行在界面上的位置会漂，录制时如果落在候选带之外就会漏采或采错。
画面（条带）都在，事后可以用新的候选带重新 OCR 一遍，覆盖 coords.jsonl。
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.coord_screen import ScreenCoordReader  # noqa: E402


def rebuild(episode: Path) -> dict:
    frames = [
        json.loads(line)
        for line in (episode / "frames.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    # 用新的「检测定位 + 精确框识别」读取器，不再写死候选带
    reader = ScreenCoordReader(None, scale=3.0)
    rows = []
    started = time.time()
    for row in frames:
        if not row.get("strip"):
            continue
        image = cv2.imdecode(
            np.fromfile(str(episode / "strips" / row["strip"]), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            continue
        coord = reader.read(image)
        if coord is not None:
            rows.append({"x": coord.x, "y": coord.y, "z": coord.z, "ts": row["ts"]})
    out = episode / "coords.jsonl"
    with out.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {
        "episode": episode.name,
        "frames": len(frames),
        "coords": len(rows),
        "rate": round(len(rows) / max(len(frames), 1), 2),
        "seconds": round(time.time() - started, 1),
    }


def main(argv: list[str]) -> int:
    if not argv:
        print("用法: python tools/flight_recoord.py <episode 目录> [...]")
        return 1
    for raw in argv:
        episode = Path(raw)
        if not episode.is_dir():
            continue
        print(rebuild(episode))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
