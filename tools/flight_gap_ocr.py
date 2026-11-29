"""从条带 OCR 出场次时间线，再统计「按键时所在段位」的间隔。

fast 录制不写 stages.json，所以直接从 strips 识别。
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.stage import StageReader, parse_stage_text  # noqa: E402

READER = StageReader(
    Path("templates/flight/stage"), region=(1140, 392, 1560, 445), allow_ocr=True, ocr_scale=6.0
)


def timeline(episode: Path) -> list[tuple[float, int, int]]:
    frames = [
        json.loads(line)
        for line in (episode / "frames.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    coords = [
        json.loads(line)
        for line in (episode / "coords.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not coords:
        return []
    t0 = min(float(r["ts"]) for r in coords)
    out = []
    for row in frames:
        if not row.get("strip"):
            continue
        image = cv2.imdecode(
            np.fromfile(str(episode / "strips" / row["strip"]), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            continue
        info = parse_stage_text(READER.ocr_text(image)) or READER.read(image)
        out.append((float(row["ts"]) - t0, int(info.stage), int(info.seg)))
    return out


def main(argv: list[str]) -> int:
    buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    for raw in argv:
        base = Path(raw)
        series = timeline(base)
        if not series:
            continue
        keys = [
            json.loads(line)
            for line in (base / "keys.jsonl").read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        t0 = series[0][0]
        presses = sorted(float(k["t"]) - t0 for k in keys if k.get("down") and k.get("key") == "space")

        def stage_at(t: float) -> tuple[int, int]:
            current = (0, 0)
            for ts, stage, seg in series:
                if ts > t:
                    break
                current = (stage, seg)
            return current

        for now, nxt in zip(presses, presses[1:]):
            gap = nxt - now
            if 0.15 <= gap <= 6.0:
                buckets[stage_at(now)].append(gap)

    print(f"{'段位':<12}{'样本':>5}{'间隔中位':>10}{'p25':>8}{'p75':>8}")
    for state in sorted(buckets):
        values = sorted(buckets[state])
        if len(values) < 3:
            continue
        stage, seg = state
        name = f"{'一级' if stage == 1 else '二级' if stage == 2 else f'阶段{stage}'}·{seg}段"
        print(
            f"{name:<12}{len(values):>5}{statistics.median(values):>9.2f}s"
            f"{values[len(values)//4]:>7.2f}s{values[3*len(values)//4]:>7.2f}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

