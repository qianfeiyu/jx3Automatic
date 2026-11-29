"""把多集的「段位 → 净高度变化」合并统计。

用法：python tools/flight_stage_agg.py data/flights/saw2_xxx data/flights/saw3_xxx ...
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


def episode_buckets(episode: Path):
    coords = [
        json.loads(line)
        for line in (episode / "coords.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    frames = [
        json.loads(line)
        for line in (episode / "frames.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not coords or not frames:
        return [], 0, 0
    t0 = min(r["ts"] for r in coords)
    heights = [(r["ts"] - t0, r["z"] / 1000.0) for r in coords]

    def height_at(t: float) -> float:
        return min(heights, key=lambda h: abs(h[0] - t))[1]

    stage_series = []
    for row in frames:
        if not row.get("strip"):
            continue
        image = cv2.imdecode(
            np.fromfile(str(episode / "strips" / row["strip"]), dtype=np.uint8), cv2.IMREAD_COLOR
        )
        if image is None:
            continue
        # 模板命中只知道层级、不知道段位，所以先试文字识别拿段位，再退回模板
        info = parse_stage_text(READER.ocr_text(image)) or READER.read(image)
        stage_series.append((row["ts"] - t0, int(info.stage), int(info.seg)))

    # 短缺口沿用上一个状态
    filled = []
    last = None
    for t, stage, seg in stage_series:
        if stage == 0 and last is not None and t - last[0] <= 0.6:
            filled.append((t, last[1], last[2]))
            last = (t, last[1], last[2])
            continue
        filled.append((t, stage, seg))
        if stage != 0:
            last = (t, stage, seg)

    runs = []
    current = None
    for t, stage, seg in filled:
        if current is None or (stage, seg) != current["state"]:
            if current is not None:
                current["end"] = t
                runs.append(current)
            current = {"state": (stage, seg), "start": t, "end": t}
        else:
            current["end"] = t
    if current is not None:
        runs.append(current)

    def height_near(t: float, tolerance: float = 0.35) -> float | None:
        """取 t 时刻附近的高度；离得太远（坐标缺口）就返回 None，避免跨段乱算。"""
        best = min(heights, key=lambda h: abs(h[0] - t))
        return best[1] if abs(best[0] - t) <= tolerance else None

    out = []
    for run in runs:
        stage, seg = run["state"]
        if stage == 0 or run["end"] - run["start"] < 0.3:
            continue
        # 两端都必须有「贴着」的高度样本，否则这段的净变化会跨过好几个段位
        start_h = height_near(run["start"])
        end_h = height_near(run["end"])
        if start_h is None or end_h is None:
            continue
        out.append(((stage, seg), end_h - start_h, run["end"] - run["start"]))
    return out, len(heights), len(stage_series)


def main(argv: list[str]) -> int:
    buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    durations: dict[tuple[int, int], list[float]] = defaultdict(list)
    for raw in argv:
        episode = Path(raw)
        if not episode.is_dir():
            continue
        rows, n_coords, n_stage = episode_buckets(episode)
        print(f"{episode.name}: {n_coords} 高度点 / {n_stage} 段位帧 → {len(rows)} 个状态片段")
        for state, delta, duration in rows:
            buckets[state].append(delta)
            durations[state].append(duration)

    print("\n合并统计（段位 → 净高度变化）")
    print(f"{'段位':<12}{'样本':>5}{'Δh中位':>9}{'Δh范围':>16}{'持续':>8}")
    total = 0
    for state in sorted(buckets):
        values = buckets[state]
        stage, seg = state
        name = f"{'一级' if stage == 1 else '二级' if stage == 2 else f'阶段{stage}'}·{seg}段"
        total += len(values)
        print(
            f"{name:<12}{len(values):>5}"
            f"{statistics.median(values):>+9.1f}"
            f"{f'{min(values):+.0f}~{max(values):+.0f}':>16}"
            f"{statistics.median(durations[state]):>7.2f}s"
        )
    print("总样本", total)

    # 落一份 JSON 给执行器用：每个段位「按一下大概升降多少米」
    artifact = {
        f"{stage}:{seg}": {
            "n": len(values),
            "median": round(statistics.median(values), 1),
            "min": round(min(values), 1),
            "max": round(max(values), 1),
            "duration": round(statistics.median(durations[(stage, seg)]), 2),
        }
        for (stage, seg), values in buckets.items()
        if len(values) >= 5
    }
    out_path = Path("models/stage_height.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(artifact, ensure_ascii=False, indent=1), encoding="utf-8")
    print("已写", out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

