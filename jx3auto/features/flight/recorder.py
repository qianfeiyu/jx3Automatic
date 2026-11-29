"""飞行采集器：帧（480×253 JPEG）+ 按键事件 + 坐标，写成一个 episode 目录。

设计文档 §6.2：`frames/NNNN.jpg`、`keys.jsonl`、`coords.jsonl`、`meta.json`
"""

from __future__ import annotations

import inspect
import json
import time
from pathlib import Path
from typing import Callable

import cv2
import numpy as np

FRAME_W, FRAME_H = 320, 180
STATIC_DIFF_THRESHOLD = 2.0


class FlightRecorder:
    """用注入的帧/按键/坐标源采集，便于离线测试。"""

    def __init__(
        self,
        frame_fn: Callable[[], np.ndarray | None],
        key_events: Callable[[], list[dict]],
        coord_fn: Callable[[], object | None],
        *,
        fps: float = 10.0,
        strip_height: int = 0,
        extra_sources: dict[str, Callable[[np.ndarray], dict | None]] | None = None,
    ) -> None:
        self.frame_fn = frame_fn
        self.key_events = key_events
        self.coord_fn = coord_fn
        # 额外信号（比如路引距离）：名字 → 给一帧返回一行 dict，落成 <名字>.jsonl
        self.extra_sources = dict(extra_sources or {})
        # 坐标源可能要吃当前帧（截屏读坐标的通道），也可能只是无参函数
        try:
            self._coord_takes_frame = len(inspect.signature(coord_fn).parameters) >= 1
        except (TypeError, ValueError):
            self._coord_takes_frame = False
        self.fps = fps
        # 顶部条带原分辨率存档：阶段字比 320×180 小图清楚得多，事后切模板用
        self.strip_height = max(0, int(strip_height))
        self.out_dir: Path | None = None
        self._frames = 0
        self._last_frame: np.ndarray | None = None
        self._diff_sum = 0.0
        self._diff_n = 0
        self._started_at = 0.0

    # --- 生命周期 -----------------------------------------------------
    @property
    def frames(self) -> int:
        """已写入的帧数（CLI 打进度用）。"""
        return self._frames

    def start(self, out_dir: Path) -> None:
        self.out_dir = Path(out_dir)
        (self.out_dir / "frames").mkdir(parents=True, exist_ok=True)
        if self.strip_height:
            (self.out_dir / "strips").mkdir(parents=True, exist_ok=True)
        # 三个 jsonl 一直开着：每帧开关文件会被杀软逐次扫描，一帧多花几十毫秒
        self._handles = {
            name: (self.out_dir / name).open("a", encoding="utf-8", newline="\n")
            for name in ("frames.jsonl", "keys.jsonl", "coords.jsonl")
        }
        self._frames = 0
        self._last_frame = None
        self._diff_sum = 0.0
        self._diff_n = 0
        self._started_at = time.time()

    def stop(self) -> dict:
        assert self.out_dir is not None
        invalid = self._diff_n == 0 or (self._diff_sum / self._diff_n) < STATIC_DIFF_THRESHOLD
        meta = {
            "frames": self._frames,
            "t0": round(self._started_at, 3),
            "duration": round(time.time() - self._started_at, 2),
            "fps": self.fps,
            "invalid": bool(invalid),
            "mean_frame_diff": round(self._diff_sum / self._diff_n, 2) if self._diff_n else 0.0,
        }
        (self.out_dir / "meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        for handle in getattr(self, "_handles", {}).values():
            try:
                handle.close()
            except Exception:  # noqa: BLE001
                pass
        self._handles = {}
        return meta

    # --- 单步 ---------------------------------------------------------
    def append_frame(self, frame: np.ndarray, ts: float | None = None, *, with_events: bool = False) -> None:
        """把一帧写进当前 episode（不带按键/坐标）——用于把「预录缓冲」补进链首。"""
        assert self.out_dir is not None
        small = cv2.resize(frame, (FRAME_W, FRAME_H), interpolation=cv2.INTER_AREA)
        idx = self._frames + 1
        cv2.imwrite(str(self.out_dir / "frames" / f"{idx:04d}.jpg"), small)
        if self._last_frame is not None:
            diff = float(np.mean(cv2.absdiff(small, self._last_frame)))
            self._diff_sum += diff
            self._diff_n += 1
        self._last_frame = small
        self._frames += 1
        row: dict = {"idx": self._frames, "ts": round(ts if ts is not None else time.time(), 3)}
        if self.strip_height:
            strip = frame[: self.strip_height, :]
            name = f"{idx:04d}.jpg"
            cv2.imwrite(str(self.out_dir / "strips" / name), strip)
            row["strip"] = name
        self._append("frames.jsonl", row)
        if with_events:
            for event in self.key_events():
                self._append("keys.jsonl", event)
            coord = self.coord_fn(frame) if self._coord_takes_frame else self.coord_fn()
            if coord is not None:
                self._append(
                    "coords.jsonl",
                    {"x": coord.x, "y": coord.y, "z": coord.z, "ts": coord.ts},
                )
            for name, source in self.extra_sources.items():
                try:
                    payload = source(frame)
                except Exception:  # noqa: BLE001
                    payload = None
                if payload is not None:
                    stamp = time.time()
                    self._append(f"{name}.jsonl", {"ts": round(stamp, 3), **payload})

    def tick(self) -> bool:
        """抓一帧 + 收按键 + 记坐标。返回 False 表示帧源结束。"""
        assert self.out_dir is not None
        frame = self.frame_fn()
        if frame is None:
            return False
        self.append_frame(frame, with_events=True)
        return True

    def run_for(self, seconds: float) -> dict:
        """阻塞采集，直到帧源结束或时间到（CLI 用）。

        注意按「本帧已花的时间」补觉：无脑 sleep(period) 会把实际帧率
        压到 1/(tick+period)，10fps 目标会掉成 5fps。
        """
        deadline = time.time() + seconds
        period = 1.0 / self.fps
        while time.time() < deadline:
            started = time.time()
            if not self.tick():
                break
            remain = period - (time.time() - started)
            if remain > 0:
                time.sleep(remain)
        return self.stop()

    def _append(self, name: str, row: dict) -> None:
        assert self.out_dir is not None
        handles = getattr(self, "_handles", None)
        handle = handles.get(name) if handles else None
        if handle is not None:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            return
        with (self.out_dir / name).open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
