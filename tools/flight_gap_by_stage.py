"""统计每个段位的按键间隔（用于校准自动推进器的节奏）。

和 interval_table 的区别：那个是把所有间隔混在一起算中位数，
这里按「按键时所在段位」分组，能看出 S3/S4/S5 切换很快、平飞才等得久。
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def _load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str]) -> int:
    buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    for raw in argv:
        base = Path(raw)
        stages = json.loads((base / "stages.json").read_text(encoding="utf-8")) if (base / "stages.json").exists() else []
        keys = _load(base / "keys.jsonl")
        if not stages or not keys:
            continue
        meta = json.loads((base / "meta.json").read_text(encoding="utf-8")) if (base / "meta.json").exists() else {}
        t0 = float(meta.get("t0") or 0.0)
        series = [(float(s["t"]), int(s["stage"]), int(s["seg"])) for s in stages]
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

    print(f"{'段位':<12}{'样本':>5}{'间隔中位':>10}{'p25':>8}{'p75':>8}")
    for state in sorted(buckets):
        values = sorted(buckets[state])
        if len(values) < 3:
            continue
        stage, seg = state
        name = f"{'一级' if stage == 1 else '二级' if stage == 2 else f'阶段{stage}'}·{seg}段"
        print(
            f"{name:<12}{len(values):>5}"
            f"{statistics.median(values):>9.2f}s"
            f"{values[len(values)//4]:>7.2f}s"
            f"{values[3*len(values)//4]:>7.2f}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
