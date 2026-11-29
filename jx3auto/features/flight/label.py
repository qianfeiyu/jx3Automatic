"""标注：坐标重采样 + 阶段字时间轴与真键对齐。

设计 §6.2 / Task 3：真键是主标签，阶段字只做校验与兜底。这里产出
``events.json``（真键 + 坐标轨迹 + 阶段跳变）和 ``stages.json``（逐帧阶段），
``stage_mismatch`` 用来判断这一集的可信度。
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Sequence

from jx3auto.features.flight.coords import Coord
from jx3auto.features.flight.stage import StageReader, parse_stage_text

MAX_GAP_S = 0.5


# --- 坐标重采样 -----------------------------------------------------------
def align_coords(coords: Sequence[Coord], t0: float, t1: float, hz: float = 10.0) -> list[Coord | None]:
    """在 [t0, t1] 上按 hz 重采样；离最近采样点超过 MAX_GAP_S 的位置为 None。"""
    if not coords:
        return []
    step = 1.0 / hz
    n = int(math.floor((t1 - t0) / step + 1e-9)) + 1
    out: list[Coord | None] = []
    for i in range(n):
        t = t0 + i * step
        out.append(_interp(coords, t))
    return out


def _interp(coords: Sequence[Coord], t: float) -> Coord | None:
    before = None
    after = None
    for c in coords:
        if c.ts <= t:
            before = c
        if c.ts >= t and after is None:
            after = c
            break
    if before is None or after is None:
        # 区间外：最近点足够近也算
        nearest = min(coords, key=lambda c: abs(c.ts - t))
        return nearest if abs(nearest.ts - t) <= MAX_GAP_S else None
    if after.ts - before.ts > MAX_GAP_S:
        return None
    if after.ts == before.ts:
        return Coord(before.x, before.y, before.z, t)
    ratio = (t - before.ts) / (after.ts - before.ts)
    return Coord(
        before.x + (after.x - before.x) * ratio,
        before.y + (after.y - before.y) * ratio,
        before.z + (after.z - before.z) * ratio,
        t,
    )


# --- JSONL 读取 -----------------------------------------------------------
def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


# --- 阶段字时间轴 ---------------------------------------------------------
def stage_rows(
    episode: Path,
    reader: StageReader,
    *,
    step: int = 1,
    limit: int | None = None,
) -> list[dict]:
    """逐帧读阶段字，返回 [{idx, t, stage, seg, src, score}]（t 为相对秒）。

    step>1 时按步长抽样（OCR 慢，冷启动切模板时用）。
    """
    import cv2
    import numpy as np

    episode = Path(episode)
    meta_path = episode / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    fps = float(meta.get("fps") or 10.0)

    rows: list[dict] = []
    # 有顶部条带时优先用条带：原分辨率，阶段字比 320×180 缩略图清楚得多
    strips = sorted((episode / "strips").glob("*.jpg"))
    frames = strips if strips else sorted((episode / "frames").glob("*.jpg"))
    if limit:
        frames = frames[:limit]
    for n, path in enumerate(frames, start=1):
        if step > 1 and (n - 1) % step:
            continue
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            continue
        info = reader.read(image)
        rows.append(
            {
                "idx": n,
                "t": round((n - 1) / fps, 3),
                "stage": int(info.stage),
                "seg": int(info.seg),
                "src": info.src,
                "score": float(info.score),
            }
        )
    # 阶段字淡入淡出会漏几帧（stage=0）：短缺口沿用上一段，避免假跳变
    filled: list[dict] = []
    last_stage = 0
    for row in rows:
        row = dict(row)
        if int(row.get("stage", 0)) == 0:
            near = filled[-1] if filled else None
            if last_stage and near is not None and float(row["t"]) - float(near["t"]) <= 0.6:
                row["stage"] = last_stage
                row["seg"] = near.get("seg", 0)
                row["src"] = "hold"
        else:
            last_stage = int(row["stage"])
        filled.append(row)
    return filled


def smooth_rows(rows: Sequence[dict], k: int = 3) -> list[dict]:
    """逐帧阶段的多数表决：金色字在闪，单帧认错会造出假跳变。"""
    if len(rows) < k:
        return list(rows)
    half = k // 2
    out: list[dict] = []
    for i, row in enumerate(rows):
        window = [r for r in rows[max(0, i - half) : i + half + 1] if int(r.get("stage", 0)) != 0]
        if not window:
            out.append(row)
            continue
        counts: dict[tuple[int, int], int] = {}
        for r in window:
            key = (int(r.get("stage", 0)), int(r.get("seg", 0)))
            counts[key] = counts.get(key, 0) + 1
        best = max(counts.items(), key=lambda kv: (kv[1], kv[0][0]))
        if best[1] * 2 > len(window) or (int(row.get("stage", 0)), int(row.get("seg", 0))) != best[0]:
            out.append({**row, "stage": best[0][0], "seg": best[0][1]})
        else:
            out.append(row)
    return out


def collapse_stages(
    rows: Sequence[dict],
    ignore_none: bool = True,
    min_hold: float = 0.25,
) -> list[dict]:
    """把逐帧阶段压成跳变序列 [{t, stage, seg}]。

    阶段字会淡入淡出（看不清的那几帧是 STAGE_NONE），不是真的跳变：
    - 默认跳过 NONE；
    - 停留短于 min_hold 秒的「假跳变」（OCR 抖动/字在闪）合并回上一段。
    """
    runs: list[dict] = []
    for row in rows:
        key = (int(row.get("stage", 0)), int(row.get("seg", 0)))
        t = float(row.get("t", 0.0))
        if ignore_none and key[0] == 0:
            continue
        if runs and (runs[-1]["stage"], runs[-1]["seg"]) == key:
            continue
        runs.append({"t": t, "stage": key[0], "seg": key[1]})

    if not runs:
        return []

    # 停留时间 = 下一段的开始 - 本段开始；最后一段用最后一帧的时间兜底。
    # 短命片段（OCR 抖动）并入前一段。
    last_t = float(rows[-1].get("t", 0.0)) if rows else 0.0
    merged: list[dict] = []
    for i, run in enumerate(runs):
        duration = (runs[i + 1]["t"] - run["t"]) if i + 1 < len(runs) else (last_t - run["t"])
        if merged and duration < min_hold:
            continue
        merged.append(dict(run))
    return [{"t": r["t"], "stage": r["stage"], "seg": r["seg"]} for r in merged]


def fill_segment_numbers(
    episode: Path,
    reader,
    transitions: Sequence[dict],
    *,
    tol: float = 0.35,
) -> list[dict]:
    """模板只认层级、不认段位：在跳变附近单独 OCR 几次，多数票取「第几段」。

    整集逐帧 OCR 太慢也没必要，跳变只有几个，每个附近看 0.7 秒。
    """
    import cv2
    import numpy as np

    episode = Path(episode)
    meta_path = episode / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    fps = float(meta.get("fps") or 10.0)

    strips = sorted((episode / "strips").glob("*.jpg"))
    frames = strips or sorted((episode / "frames").glob("*.jpg"))
    if not frames:
        return list(transitions)

    out: list[dict] = []
    for tr in transitions:
        t = float(tr.get("t", 0.0))
        lo = max(0, int((t - tol) * fps))
        hi = min(len(frames) - 1, int((t + tol) * fps))
        votes: dict[int, int] = {}
        for i in range(lo, hi + 1):
            image = cv2.imdecode(np.fromfile(str(frames[i]), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None:
                continue
            parsed = parse_stage_text(reader.ocr_text(image))
            if parsed is not None and parsed.seg:
                votes[parsed.seg] = votes.get(parsed.seg, 0) + 1
        row = dict(tr)
        if votes:
            row["seg"] = max(votes.items(), key=lambda kv: kv[1])[0]
        out.append(row)
    return out


def propagate_segments(rows: Sequence[dict], transitions: Sequence[dict]) -> list[dict]:
    """把跳变处的段位向后铺开：两跳之间所有帧都算「第 N 段」。"""
    if not transitions:
        return list(rows)
    out: list[dict] = []
    index = 0
    current = (int(transitions[0]["stage"]), int(transitions[0].get("seg", 0)))
    for row in rows:
        t = float(row.get("t", 0.0))
        while index + 1 < len(transitions) and float(transitions[index + 1]["t"]) <= t:
            index += 1
            current = (int(transitions[index]["stage"]), int(transitions[index].get("seg", 0)))
        patched = dict(row)
        if int(row.get("stage", 0)) != 0:
            patched["stage"] = current[0]
            # 跳变处 OCR 拿到的段位，比模板的 0 更有信息量
            if current[1]:
                patched["seg"] = current[1]
        out.append(patched)
    return out


def align_stage_to_keys(
    transitions: Sequence[dict],
    keys: Sequence[dict],
    tol: float = 0.12,
) -> dict:
    """阶段跳变与真键 down 事件比对，返回匹配对与不匹配计数。"""
    downs = [k for k in keys if k.get("down")]
    used: set[int] = set()
    pairs: list[dict] = []
    for event in downs:
        t = float(event.get("t", 0.0))
        best_i, best_dt = None, None
        for i, tr in enumerate(transitions):
            if i in used:
                continue
            dt = abs(float(tr["t"]) - t)
            if best_dt is None or dt < best_dt:
                best_i, best_dt = i, dt
        if best_i is not None and best_dt is not None and best_dt <= tol:
            used.add(best_i)
            pairs.append(
                {
                    "key": event.get("key"),
                    "key_t": round(t, 3),
                    "stage_t": round(float(transitions[best_i]["t"]), 3),
                    "stage": int(transitions[best_i]["stage"]),
                    "dt": round(float(transitions[best_i]["t"]) - t, 3),
                }
            )
    matched_ts = {p["key_t"] for p in pairs}
    unmatched_keys = [k for k in downs if round(float(k.get("t", 0.0)), 3) not in matched_ts]
    unmatched_stages = [tr for i, tr in enumerate(transitions) if i not in used]
    return {
        "tol": tol,
        "matched": pairs,
        "unmatched_keys": len(unmatched_keys),
        "unmatched_stages": len(unmatched_stages),
        "stage_mismatch": len(unmatched_stages),
    }


def label_episode(
    episode: Path,
    reader: StageReader | None = None,
    *,
    step: int = 1,
) -> dict:
    """给一集写 stages.json（逐帧阶段）与 events.json（键 + 跳变 + 对齐）。

    没有 reader 时跳过阶段识别（只写键事件与坐标），不报错。
    """
    episode = Path(episode)
    meta_path = episode / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    t0 = float(meta.get("t0") or 0.0)
    keys = [
        {**row, "t": round(float(row.get("t", 0.0)) - t0, 3)} for row in _load_jsonl(episode / "keys.jsonl")
    ]
    coords = [
        {**row, "ts": round(float(row.get("ts", 0.0)) - t0, 3)}
        for row in _load_jsonl(episode / "coords.jsonl")
    ]

    rows: list[dict] = []
    transitions: list[dict] = []
    alignment: dict = {}
    if reader is not None:
        rows = stage_rows(episode, reader, step=step)
        transitions = collapse_stages(rows)
        transitions = fill_segment_numbers(episode, reader, transitions)
        # 模板只给层级，段位只在跳变处 OCR 得到；把它向后铺开，逐帧才有「第几段」
        rows = propagate_segments(rows, transitions)
        alignment = align_stage_to_keys(transitions, keys)
        (episode / "stages.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    summary = {
        "t0": t0,
        "frames": int(meta.get("frames") or 0),
        "stage_rows": len(rows),
        "keys": len(keys),
        "key_downs": len([k for k in keys if k.get("down")]),
        "coords": len(coords),
        "stage_transitions": len(transitions),
        "stage_alignment": alignment,
    }
    payload = {"summary": summary, "keys": keys, "coords": coords, "transitions": transitions}
    (episode / "events.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return summary


def stage_vector(stage: int, seg: int) -> list[float]:
    """给 dataset 用的阶段特征：4 类 onehot + 段位归一化。"""
    vec = [0.0, 0.0, 0.0, 0.0]
    if 0 <= int(stage) < 4:
        vec[int(stage)] = 1.0
    seg_norm = min(max(int(seg), 0), 6) / 6.0
    return vec + [seg_norm]
