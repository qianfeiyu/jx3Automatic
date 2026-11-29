"""把一集录像按「飞行链」切开（离线，不需要游戏、不需要管理员）。

用法：
    python -m jx3auto.features.flight.split --episode data/flights/20261110-222334
    python -m jx3auto.features.flight.split --all          # 切 data/flights 下全部

为什么需要：一集 30 秒里常混着「起飞→落地→再起飞」，距离和高度对不齐，
滑翔比能漂到 104~1681。切成一链一集之后才谈得上标定意图规则。
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from jx3auto.features.flight.chain import ChainSplitter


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


def chain_windows(stage_rows: list[dict], *, end_gap: float = 0.8, min_duration: float = 1.5) -> list[tuple[float, float]]:
    """从逐帧阶段序列里找出每条链的时间区间。"""
    splitter = ChainSplitter(end_gap=end_gap, min_duration=min_duration)
    windows: list[tuple[float, float]] = []
    start = None
    for row in stage_rows:
        t = float(row.get("t", 0.0))
        action = splitter.update(int(row.get("stage", 0)), t)
        if action == "start":
            start = t
        elif action == "end" and start is not None:
            windows.append((start, splitter.last_seen))
            start = None
    if start is not None:
        windows.append((start, splitter.last_seen))
    return windows


def split_episode(episode: Path, *, write: bool = True) -> list[Path]:
    episode = Path(episode)
    stages_path = episode / "stages.json"
    if not stages_path.exists():
        return []
    stage_rows = json.loads(stages_path.read_text(encoding="utf-8"))
    windows = chain_windows(stage_rows)
    if not windows:
        return []

    meta = json.loads((episode / "meta.json").read_text(encoding="utf-8")) if (episode / "meta.json").exists() else {}
    t0 = float(meta.get("t0") or 0.0)
    frames = _load_jsonl(episode / "frames.jsonl")
    keys = _load_jsonl(episode / "keys.jsonl")
    coords = _load_jsonl(episode / "coords.jsonl")

    out_dirs: list[Path] = []
    for index, (start, end) in enumerate(windows, start=1):
        target = episode.parent / f"{episode.name}_c{index:02d}"
        if write:
            if target.exists():
                shutil.rmtree(target)
            (target / "frames").mkdir(parents=True)
            if (episode / "strips").is_dir():
                (target / "strips").mkdir()

        picked = [row for row in frames if start <= float(row["ts"]) - t0 <= end]
        if not picked:
            continue
        # 帧号重排，文件名跟着改
        mapping: dict[int, int] = {}
        for new_index, row in enumerate(picked, start=1):
            old = int(row["idx"])
            mapping[old] = new_index
            if write:
                src = episode / "frames" / f"{old:04d}.jpg"
                if src.exists():
                    shutil.copyfile(src, target / "frames" / f"{new_index:04d}.jpg")
                strip = episode / "strips" / f"{old:04d}.jpg"
                if strip.exists():
                    shutil.copyfile(strip, target / "strips" / f"{new_index:04d}.jpg")
        if write:
            with (target / "frames.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
                for new_index, row in enumerate(picked, start=1):
                    fh.write(json.dumps({**row, "idx": new_index}, ensure_ascii=False) + "\n")
            for name, source in (("keys.jsonl", keys), ("coords.jsonl", coords)):
                stamp = "t" if name == "keys.jsonl" else "ts"
                with (target / name).open("w", encoding="utf-8", newline="\n") as fh:
                    for row in source:
                        value = float(row.get(stamp, 0.0)) - t0
                        if start <= value <= end:
                            fh.write(json.dumps({**row, stamp: round(value, 3)}, ensure_ascii=False) + "\n")
            (target / "meta.json").write_text(
                json.dumps(
                    {
                        "frames": len(picked),
                        "t0": 0.0,
                        "duration": round(end - start, 2),
                        "fps": float(meta.get("fps") or 10.0),
                        "invalid": False,
                        "chain": {"source": episode.name, "start": round(start, 2), "end": round(end, 2)},
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
        out_dirs.append(target)
    return out_dirs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按飞行链切分已录制的 episode")
    parser.add_argument("--episode", default=None)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--data", default="data/flights")
    args = parser.parse_args(argv)

    episodes = [Path(args.episode)] if args.episode else sorted(
        p for p in Path(args.data).glob("*") if (p / "stages.json").exists()
    )
    total = 0
    for episode in episodes:
        made = split_episode(episode)
        total += len(made)
        print(f"{episode.name}: {len(made)} 条链 {[p.name for p in made]}")
    print("合计", total, "条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
