"""测试辅助：合成一个 episode 目录。"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np


def make_episode(
    root: Path,
    *,
    n_frames: int = 5,
    keys: list[dict] | None = None,
    coords: list[dict] | None = None,
    fps: int = 10,
    offset: int = 0,
    t0: float = 0.0,
) -> Path:
    ep = root / "ep"
    (ep / "frames").mkdir(parents=True, exist_ok=True)
    for i in range(n_frames):
        frame = np.full((180, 320, 3), (i * 30 + offset) % 255, dtype=np.uint8)
        cv2.imwrite(str(ep / "frames" / f"{i + 1:04d}.jpg"), frame)
    (ep / "meta.json").write_text(
        json.dumps({"frames": n_frames, "fps": fps, "invalid": False, "t0": t0}), encoding="utf-8"
    )
    with (ep / "keys.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for row in keys or []:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with (ep / "coords.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for row in coords or []:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return ep
