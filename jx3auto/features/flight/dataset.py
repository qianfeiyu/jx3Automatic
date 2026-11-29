"""数据集：把 episode 目录变成 (图像, 状态, 动作, 到下次按键的时间)。"""

from __future__ import annotations

import json
from enum import IntEnum
from pathlib import Path
from typing import Iterable, Sequence

import cv2
import numpy as np
import torch
from torch.utils.data import Dataset


class Action(IntEnum):
    SPACE = 0
    SHIFT = 1
    TURN_LEFT = 2
    TURN_RIGHT = 3


_ACTION_BY_KEY = {
    "space": Action.SPACE,
    "shift": Action.SHIFT,
    "turn_left": Action.TURN_LEFT,
    "turn_right": Action.TURN_RIGHT,
}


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


STATE_DIM = 11


def _state_vector(
    dist: float,
    angle_deg: float,
    vrate: float,
    stage: int,
    since_last: float = 0.0,
    last_action: int = -1,
) -> np.ndarray:
    """11 维状态：距离、方向 sin/cos、高度变化率、阶段 onehot(4)、

    距上一次按键的秒数、上一个按键 onehot(2)。

    最后三项是关键：只看单帧画面推不出「该按了没有」，但「多久没按了」
    加上阶段，节奏信息就有了。
    """
    ang = np.deg2rad(angle_deg)
    vec = np.zeros(STATE_DIM, dtype=np.float32)
    vec[0] = min(max(dist / 1000.0, 0.0), 1.0)
    vec[1] = np.sin(ang)
    vec[2] = np.cos(ang)
    vec[3] = float(np.clip(vrate / 50.0, -1.0, 1.0))
    if 0 <= stage < 4:
        vec[4 + stage] = 1.0
    vec[8] = float(np.clip(since_last / 3.0, 0.0, 1.0))
    if last_action == 0:
        vec[9] = 1.0
    elif last_action == 1:
        vec[10] = 1.0
    return vec


def preprocess(frame: np.ndarray) -> torch.Tensor:
    """BGR 帧 → RGB 320×180 float[3,180,320]（训练与推理共用）。"""
    img = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    img = cv2.resize(img, (320, 180), interpolation=cv2.INTER_AREA)
    return torch.from_numpy(img).permute(2, 0, 1).float() / 255.0


class FlightDataset(Dataset):
    """每个样本 = 一帧 + 该帧之后的下一次按键。"""

    def __init__(self, episodes: Sequence[Path], target_dist: float = 0.0) -> None:
        self.samples: list[tuple[Path, int, int, float, np.ndarray]] = []
        for ep in episodes:
            self._collect(Path(ep), target_dist)

    def _collect(self, ep: Path, target_dist: float) -> None:
        meta_path = ep / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
        if meta.get("invalid"):
            return
        fps = float(meta.get("fps") or 10.0)
        t0 = float(meta.get("t0") or 0.0)
        # 统一到「相对录制起点」的时间轴：真键/坐标都是 epoch，帧时间戳或 idx/fps
        frame_ts = {
            int(row.get("idx", 0)): float(row["ts"]) - t0
            for row in _load_jsonl(ep / "frames.jsonl")
            if "ts" in row
        }
        keys = [
            {**r, "t": float(r["t"]) - t0}
            for r in _load_jsonl(ep / "keys.jsonl")
            if r.get("down") and r.get("key") in _ACTION_BY_KEY
        ]
        coords = [{**r, "ts": float(r["ts"]) - t0} for r in _load_jsonl(ep / "coords.jsonl") if "ts" in r]
        # 屏幕读坐标偶尔会少一位/多拼一截，先剔掉跳变过大的行，否则高度变化率全是噪声
        from jx3auto.features.flight.coords import filter_jumps

        coords = filter_jumps(coords)
        stages = [
            {"t": float(r.get("t", 0.0)), "stage": int(r.get("stage", 0)), "seg": int(r.get("seg", 0))}
            for r in _load_stages(ep / "stages.json")
        ]
        start = coords[0] if coords else None
        frames = sorted((ep / "frames").glob("*.jpg"))
        for n, frame_path in enumerate(frames, start=1):
            t = frame_ts.get(n, (n - 1) / fps)
            nxt = next((k for k in keys if k["t"] > t), None)
            if nxt is None:
                continue
            coord = _nearest_coord_at(coords, t)
            if coord is None:  # 坐标缺口 > 500ms，不拿它当标签
                continue
            dist = _distance(coord, start) if start is not None else 0.0
            vrate = _vertical_rate(coords, t) / 1000.0  # 界面高度是毫米，换算成米/秒
            stage = _stage_at(stages, t)
            since_last, last_action = _since_last_key(keys, t)
            state = _state_vector(dist, 0.0, vrate, stage, since_last, last_action)
            action = int(_ACTION_BY_KEY[nxt["key"]])
            self.samples.append((frame_path, n, action, float(nxt["t"] - t), state))

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, i: int):
        frame_path, _idx, action, t_next, state = self.samples[i]
        img = cv2.imread(str(frame_path))
        if img is None:
            raise FileNotFoundError(frame_path)
        return preprocess(img), torch.from_numpy(state), action, float(t_next)


def _load_stages(path: Path) -> list[dict]:
    """stages.json 是一个 JSON 数组（label 写出来的），兼容老的 JSONL 目录。"""
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8", errors="ignore").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return _load_jsonl(path)
    return data if isinstance(data, list) else []


def _since_last_key(keys: list[dict], t: float) -> tuple[float, int]:
    """t 时刻距离上一次按键多少秒，以及那个键的类别（0=空格 1=Shift，-1=还没按过）。"""
    last_t, last_action = 0.0, -1
    for key in keys:
        if float(key["t"]) > t:
            break
        last_t = float(key["t"])
        last_action = int(_ACTION_BY_KEY[key["key"]])
    return t - last_t if last_action >= 0 else 0.0, last_action


def _stage_at(stages: list[dict], t: float) -> int:
    """取该时刻之前的最后一个阶段；没有 stages.json 就是 0。"""
    current = 0
    for row in stages:
        if float(row["t"]) > t:
            break
        current = int(row["stage"])
    return current


def _distance(a, b) -> float:
    return ((a.x - b["x"]) ** 2 + (a.y - b["y"]) ** 2) ** 0.5


MAX_GAP_S = 0.5


def _nearest_coord_at(coords: list[dict], t: float):
    """离 t 最近的坐标；前后缺口都超过 MAX_GAP_S 时返回 None。"""
    if not coords:
        return None
    before = [c for c in coords if c["ts"] <= t]
    after = [c for c in coords if c["ts"] >= t]
    if not before or not after:
        return None
    b = max(before, key=lambda c: c["ts"])
    a = min(after, key=lambda c: c["ts"])
    if a["ts"] - b["ts"] > MAX_GAP_S or t - b["ts"] > MAX_GAP_S or a["ts"] - t > MAX_GAP_S:
        return None
    ratio = 0.0 if a["ts"] == b["ts"] else (t - b["ts"]) / (a["ts"] - b["ts"])
    from types import SimpleNamespace

    return SimpleNamespace(
        x=b["x"] + (a["x"] - b["x"]) * ratio,
        y=b["y"] + (a["y"] - b["y"]) * ratio,
        z=b["z"] + (a["z"] - b["z"]) * ratio,
        ts=t,
    )


def _nearest_coord(coords: list[dict], t: float):
    """返回离 t 最近的坐标行（dict），没有则 None。"""
    if not coords:
        return None
    from types import SimpleNamespace

    nearest = min(coords, key=lambda c: abs(float(c.get("ts", 0.0)) - t))
    return SimpleNamespace(
        x=float(nearest.get("x", 0.0)),
        y=float(nearest.get("y", 0.0)),
        z=float(nearest.get("z", 0.0)),
        ts=float(nearest.get("ts", 0.0)),
    )


def _vertical_rate(coords: list[dict], t: float) -> float:
    """按前后 0.3s 的 z 变化估高度变化率（尺/秒）。"""
    if len(coords) < 2:
        return 0.0
    before = [c for c in coords if float(c.get("ts", 0)) <= t]
    after = [c for c in coords if float(c.get("ts", 0)) >= t]
    if not before or not after:
        return 0.0
    b = max(before, key=lambda c: float(c.get("ts", 0)))
    a = min(after, key=lambda c: float(c.get("ts", 0)))
    dt = float(a.get("ts", 0)) - float(b.get("ts", 0))
    if dt <= 1e-6:
        return 0.0
    return (float(a.get("z", 0)) - float(b.get("z", 0))) / dt


def split_episodes(
    episodes: Iterable[Path], val_ratio: float = 0.2, seed: int = 0
) -> tuple[list[Path], list[Path]]:
    """按集划分，保证同一集不会同时出现在训练和验证。"""
    eps = list(episodes)
    rng = np.random.default_rng(seed)
    order = list(rng.permutation(len(eps)))
    vals = max(1, int(round(len(eps) * val_ratio))) if eps else 0
    val = [eps[i] for i in order[:vals]]
    train = [eps[i] for i in order[vals:]]
    return train, val
