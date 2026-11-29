"""逐个帧打印坐标识别过程：原始文本、位数、是否被拒、被拒在哪一步。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.coord_screen import (  # noqa: E402
    _COORD_SHAPE_RE,
    ScreenCoordReader,
    clean_coord_text,
)
from jx3auto.features.flight.coords import parse_coord_line, parse_coord_tolerant  # noqa: E402


def main(argv: list[str]) -> int:
    episode = Path(argv[0])
    limit = int(argv[1]) if len(argv) > 1 else 6
    frames = [
        json.loads(line)
        for line in (episode / "frames.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    strips = [row for row in frames if row.get("strip")]

    reader = ScreenCoordReader(None, scale=4.0)
    shown = 0
    for row in strips:
        if shown >= limit:
            break
        image = cv2.imdecode(
            np.fromfile(str(episode / "strips" / row["strip"]), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            continue
        pad = np.zeros((1351, 2560, 3), dtype=np.uint8)
        pad[: image.shape[0], : image.shape[1]] = image

        coord = reader.read(pad)
        if reader.region is None:
            continue
        if shown < limit:
            text = clean_coord_text(reader.read_text(pad, region=reader.region))
            match = _COORD_SHAPE_RE.search(text)
            span = match.group(0) if match else None
            strict = parse_coord_line(span) if span else None
            tolerant = parse_coord_line(text) or parse_coord_tolerant(text, None)
            print(
                f"{row['strip']} read={'None' if coord is None else (round(coord.x), round(coord.y), round(coord.z))}\n"
                f"    text={text!r}\n"
                f"    span={span!r} span_digits={0 if not span else sum(c.isdigit() for c in span)}\n"
                f"    last_digits={reader._last_digits} strict={strict} tolerant={tolerant}"
            )
            shown += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
