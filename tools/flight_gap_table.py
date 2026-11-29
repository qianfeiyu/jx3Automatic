"""从录屏生成「每个段位的按键间隔表」，供自动推进器使用。

背景：之前 models/interval_table.json 来自「演示节奏」的录屏（放慢了），
所以自动按键偏慢。这个工具直接按「按键发生时所在段位」统计间隔，
拿到一集真实节奏的录屏后重跑一遍，自动推进器就会跟着变快。

用法：
    python tools/flight_gap_table.py data/flights/xxx [data/flights/yyy ...]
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

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "models" / "interval_table.json"

READER = StageReader(
    Path("templates/flight/stage"), region=(1140, 392, 1560, 445), allow_ocr=True, ocr_scale=6.0
)


def timeline(episode: Path) -> tuple[list[tuple[float, int, int]], float]:
    """返回 (相对时间线, 绝对基准 t0)。

    时间线用「相对坐标起点的秒数」，按键时间是绝对的 epoch 秒，
    必须用同一个 t0 换算，否则两边对不上（以前就栽在这里）。
    """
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
        return [], 0.0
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
    return out, t0


def main(argv: list[str]) -> int:
    if not argv:
        print("用法: python tools/flight_gap_table.py <episode 目录> [...]")
        return 1

    buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    for raw in argv:
        base = Path(raw)
        if not base.is_dir():
            continue
        series, t0 = timeline(base)
        keys_path = base / "keys.jsonl"
        if not series or not keys_path.exists():
            continue
        keys = [
            json.loads(line)
            for line in keys_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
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
            if not (0.15 <= gap <= 6.0):
                continue
            buckets[stage_at(now)].append(gap)

    by_state: dict[str, dict] = {}
    by_stage: dict[str, list[float]] = defaultdict(list)
    for (stage, seg), values in buckets.items():
        if stage == 0:
            continue
        by_stage[str(stage)].extend(values)
        if len(values) >= 5:
            ordered = sorted(values)
            by_state[f"{stage}:{seg}"] = {
                "n": len(values),
                "median": round(statistics.median(values), 3),
                "p25": round(ordered[len(ordered) // 4], 3),
                "p75": round(ordered[3 * len(ordered) // 4], 3),
            }

    fallback: dict[str, dict] = {}
    for stage, values in by_stage.items():
        ordered = sorted(values)
        fallback[stage] = {
            "n": len(values),
            "median": round(statistics.median(values), 3),
            "p25": round(ordered[len(ordered) // 4], 3),
            "p75": round(ordered[3 * len(ordered) // 4], 3),
        }

    table = {"by_state": by_state, "by_stage": fallback}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(table, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"写入 {OUT}")
    print("按段位：")
    for key, row in sorted(by_state.items()):
        print(f"  {key}  n={row['n']:<4} 中位 {row['median']}s")
    print("按层级：")
    for key, row in sorted(fallback.items()):
        print(f"  {key}  n={row['n']:<4} 中位 {row['median']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
