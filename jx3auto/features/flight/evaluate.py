"""评估：离线指标（动作准确率、时机误差）与落点误差。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence


def offline_metrics(preds: dict, targets: dict) -> dict[str, float]:
    """preds/targets 都含 action 与 t 两个等长列表。"""
    actions = list(targets["action"])
    pred_actions = list(preds["action"])
    times = [float(x) for x in targets["t"]]
    pred_times = [float(x) for x in preds["t"]]
    n = max(len(actions), 1)
    correct = sum(1 for a, b in zip(pred_actions, actions) if a == b)
    errs = sorted(abs(p - t) for p, t in zip(pred_times, times))
    p90 = errs[min(len(errs) - 1, int(len(errs) * 0.9))] if errs else 0.0
    return {
        "action_acc": correct / n,
        "time_mae": sum(errs) / max(len(errs), 1),
        "time_p90": p90,
    }


def landing_error(episode: Path, target: tuple[float, float]) -> float:
    """落点误差（尺）：最后一帧坐标到目标点的平面距离。"""
    path = Path(episode) / "coords.jsonl"
    rows: Sequence[dict] = []
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if not rows:
        return float("inf")
    last = rows[-1]
    dx = float(last.get("x", 0.0)) - float(target[0])
    dy = float(last.get("y", 0.0)) - float(target[1])
    return (dx * dx + dy * dy) ** 0.5
