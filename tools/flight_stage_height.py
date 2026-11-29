"""统计「每个段位爬升/下降多少米」——意图层最需要的一张表。

做法：用条带原分辨率 OCR 出逐帧段位（逍遥游·N段 / 鹤意·N段），
和 9.5Hz 的高度序列对齐，然后按「连续的同一段位」切片，算每片的净变化。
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

from jx3auto.features.flight.stage import StageReader  # noqa: E402


def main(argv: list[str]) -> int:
    episode = Path(argv[0])
    coords = [
        json.loads(line)
        for line in (episode / "coords.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not coords:
        print("没有坐标")
        return 1
    t0 = min(r["ts"] for r in coords)
    heights = [(r["ts"] - t0, r["z"] / 1000.0) for r in coords]

    reader = StageReader(Path("templates/flight/stage"), region=(1140, 392, 1560, 445), allow_ocr=True, ocr_scale=6.0)
    frames = json.loads((episode / "meta.json").read_text(encoding="utf-8")) if (episode / "meta.json").exists() else {}
    strips = {}
    for line in (episode / "frames.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("strip"):
            strips[row["idx"]] = (row["ts"] - t0, row["strip"])

    stage_series = []
    for idx in sorted(strips):
        t, name = strips[idx]
        image = cv2.imdecode(np.fromfile(str(episode / "strips" / name), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            continue
        info = reader.read(image)
        stage_series.append((t, int(info.stage), int(info.seg)))

    # 中间偶尔认不出（stage=0）不代表状态变了：短缺口沿用上一个状态，否则切片会被切碎
    filled = []
    last = None
    for t, stage, seg in stage_series:
        if stage == 0 and last is not None:
            last_t, last_stage, last_seg = last
            if t - last_t <= 0.6:
                filled.append((t, last_stage, last_seg))
                last = (t, last_stage, last_seg)
                continue
        filled.append((t, stage, seg))
        if stage != 0:
            last = (t, stage, seg)
    stage_series = filled

    print(f"高度样本 {len(heights)} | 段位样本 {len(stage_series)}")

    def height_at(t):
        best = min(heights, key=lambda h: abs(h[0] - t))
        return best[1]

    # 连续同段位切片
    runs = []
    current = None
    for t, stage, seg in stage_series:
        if current is None or (stage, seg) != (current["state"]):
            if current is not None:
                current["end"] = t
                runs.append(current)
            current = {"state": (stage, seg), "start": t, "end": t}
        else:
            current["end"] = t
    if current is not None:
        runs.append(current)

    buckets = defaultdict(list)
    durations = defaultdict(list)
    for run in runs:
        stage, seg = run["state"]
        if stage == 0:
            continue
        start, end = run["start"], run["end"]
        if end - start < 0.25:
            continue
        delta = height_at(end) - height_at(start)
        buckets[(stage, seg)].append(delta)
        durations[(stage, seg)].append(end - start)

    print("\n段位 → 净高度变化（米）/ 持续（秒）")
    for key in sorted(buckets):
        values = buckets[key]
        if len(values) < 2:
            continue
        stage, seg = key
        name = f"{'一级' if stage == 1 else '二级' if stage == 2 else f'阶段{stage}'}·{seg}段"
        print(
            f"  {name:<10} n={len(values):<3} "
            f"Δh 中位 {statistics.median(values):+6.1f}  范围 {min(values):+.1f}~{max(values):+.1f}  "
            f"持续 {statistics.median(durations[key]):.2f}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
