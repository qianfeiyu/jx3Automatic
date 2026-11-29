"""大轻功的计时策略：按「当前状态 → 该等多久再按空格」的统计表。

思路来自 2026-11-11 的实验：单帧画面预测按键时刻的 F1 只有 0.28，
和「距上次按键多久」这条单特征规则完全一样，说明时机是计时问题而不是视觉问题。
所以这里不再用神经网络猜时刻，只用数据统计每个状态的中位间隔，
再由执行器「按完看段位有没有前进，没进就重按」来兜底。
"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Iterable, Sequence

DEFAULT_TABLE = Path(__file__).resolve().parents[3] / "models" / "interval_table.json"


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def stage_at(series: Sequence[dict], t: float) -> tuple[int, int]:
    """取 t 时刻的状态 (stage, seg)；没有标注就是 (0, 0)。"""
    current = (0, 0)
    for row in series:
        if float(row["t"]) > t:
            break
        current = (int(row["stage"]), int(row["seg"]))
    return current


def build_table(episodes: Iterable[Path], *, min_samples: int = 5) -> dict:
    """统计「在某个状态下按下后再过多久按下一个键」。

    那些「按下后段位立刻变了」的间隔是真正的进阶节奏；没变的多半是空按/失败重按。
    """
    buckets: dict[tuple[int, int], list[float]] = defaultdict(list)
    for ep in episodes:
        ep = Path(ep)
        meta_path = ep / "meta.json"
        if not meta_path.exists():
            continue
        t0 = float(json.loads(meta_path.read_text(encoding="utf-8")).get("t0") or 0.0)
        stages = json.loads((ep / "stages.json").read_text(encoding="utf-8")) if (ep / "stages.json").exists() else []
        stages = [{"t": float(r.get("t", 0.0)), "stage": int(r.get("stage", 0)), "seg": int(r.get("seg", 0))} for r in stages]
        downs = [float(r["t"]) - t0 for r in _load_jsonl(ep / "keys.jsonl") if r.get("down")]
        if not stages or len(downs) < 2:
            continue
        for now, nxt in zip(downs, downs[1:]):
            delta = nxt - now
            if not (0.05 <= delta <= 2.5):
                continue
            stage, seg = stage_at(stages, now)
            if stage == 0:
                continue
            buckets[(stage, seg)].append(delta)

    table: dict[str, dict] = {}
    by_stage: dict[int, list[float]] = defaultdict(list)
    for (stage, seg), values in buckets.items():
        by_stage[stage].extend(values)
        if len(values) >= min_samples:
            table[f"{stage}:{seg}"] = {
                "n": len(values),
                "median": round(statistics.median(values), 3),
                "p25": round(sorted(values)[len(values) // 4], 3),
                "p75": round(sorted(values)[3 * len(values) // 4], 3),
            }
    fallback = {}
    for stage, values in by_stage.items():
        if values:
            fallback[str(stage)] = {
                "n": len(values),
                "median": round(statistics.median(values), 3),
                "p25": round(sorted(values)[len(values) // 4], 3),
                "p75": round(sorted(values)[3 * len(values) // 4], 3),
            }
    return {"by_state": table, "by_stage": fallback}


def wait_time(table: dict, stage: int, seg: int) -> float:
    """查表：优先精确状态，其次同阶段，最后給 1.0 秒兜底。"""
    exact = table.get("by_state", {}).get(f"{stage}:{seg}")
    if exact:
        return float(exact["median"])
    by_stage = table.get("by_stage", {}).get(str(stage))
    if by_stage:
        return float(by_stage["median"])
    return 1.0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="统计大轻功的按键间隔表")
    parser.add_argument("--data", default="data/flights")
    parser.add_argument("--out", default=str(DEFAULT_TABLE))
    args = parser.parse_args(argv)

    episodes = sorted(p for p in Path(args.data).glob("*") if (p / "frames").is_dir())
    table = build_table(episodes)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(table, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"episodes={len(episodes)} -> {out}")
    print("按阶段:")
    for key, row in sorted(table["by_stage"].items()):
        print(f"  stage {key}: n={row['n']} median={row['median']}s p25={row['p25']} p75={row['p75']}")
    print("按状态 (stage:seg):")
    for key, row in sorted(table["by_state"].items()):
        print(f"  {key}: n={row['n']} median={row['median']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
