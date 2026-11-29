"""目标点表：把「任务点 → 游戏坐标」记下来，以后算距离不再依赖路引识别。

为什么这么做（2026-11-15 主人的思路）：
路引（绿菱形）的 OCR 很不稳——远了图标小、近了图标变形、旁边有别的 UI 会粘字。
但坐标我们一直能读到。所以只要**在目标点站一次**把坐标记下来，
之后「离目标多远」就是两个坐标相减，跟画面无关。

还需要一个比例尺：游戏坐标单位 → 尺。
标定方法：在任意位置同时读「路引距离（尺）」和「离目标点的坐标距离」，
两者相除就是比例尺；多采几个点取中位数。
"""

from __future__ import annotations

import json
import statistics
import time
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[3] / "data" / "quest_targets.json"


def load(path: Path | str = DEFAULT_PATH) -> dict:
    path = Path(path)
    if not path.exists():
        return {"targets": {}, "units_per_chi": None, "calibration": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save(data: dict, path: Path | str = DEFAULT_PATH) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def record_target(
    name: str,
    coord: tuple[float, float, float],
    *,
    path: Path | str = DEFAULT_PATH,
    note: str = "",
) -> dict:
    """在目标点站定后调用一次，把当前坐标存成这个任务的目标点。"""
    data = load(path)
    data["targets"][name] = {
        "x": float(coord[0]),
        "y": float(coord[1]),
        "z": float(coord[2]),
        "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "note": note,
    }
    save(data, path)
    return data["targets"][name]


def add_calibration(units: float, chi: float, *, path: Path | str = DEFAULT_PATH) -> float:
    """喂一个「坐标距离 / 对应尺数」的样本，返回当前比例尺（坐标单位/尺）。"""
    data = load(path)
    if chi <= 0 or units <= 0:
        raise ValueError("distance must be positive")
    data.setdefault("calibration", []).append({"units": round(units, 1), "chi": round(chi, 1)})
    ratios = [row["units"] / row["chi"] for row in data["calibration"] if row["chi"] > 0]
    data["units_per_chi"] = round(statistics.median(ratios), 3)
    save(data, path)
    return data["units_per_chi"]


def horizontal_distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    """两个坐标的水平距离（坐标单位）。"""
    dx = float(b[0]) - float(a[0])
    dy = float(b[1]) - float(a[1])
    return (dx * dx + dy * dy) ** 0.5


def distance_to_target(
    current: tuple[float, float, float],
    name: str,
    *,
    path: Path | str = DEFAULT_PATH,
) -> float | None:
    """离目标点还有多少尺；没有比例尺或没记过这个目标就返回 None。"""
    data = load(path)
    target = data.get("targets", {}).get(name)
    scale = data.get("units_per_chi")
    if not target or not scale:
        return None
    units = horizontal_distance(current, (target["x"], target["y"], target["z"]))
    return round(units / scale, 1)
