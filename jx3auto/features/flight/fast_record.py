"""高频录制：抓屏和 OCR 拆成两个线程，互不阻塞。

原来的单线程循环里，一帧要依次做「抓屏 48ms → 写条带 25ms → 坐标 OCR 25~60ms → 路引匹配 130ms」，
加一起 250ms 起步，实测只有 2.6 fps；而轻功一段约 1 秒，采样太稀会把「先爬升后下降」的
锯齿平均成一条平线。

拆开之后：
  抓屏线程：只管抓帧、写小图/条带、收按键 —— 目标 10~12 fps
  OCR 线程：从队列取最新一帧，读坐标（每帧）、读路引距离（每 N 帧）—— 慢也没关系，
           队列只留最新帧，过期帧直接丢，不会拖慢抓屏

输出的 jsonl 格式与 FlightRecorder 完全一致（frames/keys/coords/quest + meta.json），
后面的标注重采样、训练、统计都能直接吃。
"""

from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path

import cv2


class FastRecorder:
    def __init__(
        self,
        out_dir: Path,
        *,
        frame_fn,
        key_events,
        fps: float = 10.0,
        strip_height: int = 480,
        strip_every: int = 1,
        coord_reader=None,
        quest_reader=None,
        quest_every: int = 3,
        workers: int = 2,
        frame_size: tuple[int, int] = (320, 180),
    ) -> None:
        self.out_dir = Path(out_dir)
        self.frame_fn = frame_fn
        self.key_events = key_events
        self.fps = fps
        self.strip_height = strip_height
        self.strip_every = max(1, strip_every)
        self.coord_reader = coord_reader
        self.quest_reader = quest_reader
        self.quest_every = max(1, quest_every)
        # onnxruntime 推理时会放开 GIL，多个 OCR 线程能真并行；单线程只有 ~4Hz 坐标
        self.workers = max(1, workers)
        self.frame_size = frame_size

        self.frames = 0
        self.coords = 0
        self.quests = 0
        self._handles: dict = {}
        self._lock = threading.Lock()
        self._queue: queue.Queue = queue.Queue(maxsize=max(2, self.workers * 2))
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._t0 = 0.0

    # --- 生命周期 ------------------------------------------------------
    def start(self) -> None:
        for name in ("frames", "strips"):
            (self.out_dir / name).mkdir(parents=True, exist_ok=True)
        for name in ("frames.jsonl", "keys.jsonl", "coords.jsonl", "quest.jsonl"):
            path = self.out_dir / name
            if path.exists():
                path.unlink()
            self._handles[name] = path.open("a", encoding="utf-8", newline="\n")
        self._t0 = time.time()
        self._stop.clear()
        if self.coord_reader is not None or self.quest_reader is not None:
            self._threads = [
                threading.Thread(target=self._ocr_loop, daemon=True) for _ in range(self.workers)
            ]
            for thread in self._threads:
                thread.start()

    def stop(self) -> dict:
        self._stop.set()
        for thread in self._threads:
            thread.join(timeout=3.0)
        for handle in self._handles.values():
            try:
                handle.close()
            except Exception:  # noqa: BLE001
                pass
        meta = {
            "frames": self.frames,
            "coords": self.coords,
            "quests": self.quests,
            "fps_target": self.fps,
            "duration": round(time.time() - self._t0, 2),
            "t0": self._t0,
            "fps": self.fps,
            "strip_height": self.strip_height,
            "invalid": self.frames == 0,
            "finished_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        (self.out_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        return meta

    # --- 线程 ----------------------------------------------------------
    def _append(self, name: str, row: dict) -> None:
        handle = self._handles.get(name)
        if handle is None:
            return
        with self._lock:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()

    def _ocr_loop(self) -> None:
        tick = 0
        while not self._stop.is_set() or not self._queue.empty():
            try:
                frame, ts = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            tick += 1
            if self.coord_reader is not None:
                try:
                    coord = self.coord_reader.read(frame)
                except Exception:  # noqa: BLE001
                    coord = None
                if coord is not None:
                    self._append(
                        "coords.jsonl",
                        {"x": coord.x, "y": coord.y, "z": coord.z, "ts": round(ts, 3)},
                    )
                    self.coords += 1
            if self.quest_reader is not None and tick % self.quest_every == 0:
                try:
                    distance, box = self.quest_reader.read(frame)
                except Exception:  # noqa: BLE001
                    distance, box = None, None
                if distance is not None:
                    self._append(
                        "quest.jsonl",
                        {"ts": round(ts, 3), "distance": distance, "box": list(box) if box else None},
                    )
                    self.quests += 1

    # --- 主循环 --------------------------------------------------------
    def run_for(self, seconds: float) -> dict:
        deadline = time.time() + seconds
        period = 1.0 / self.fps
        while time.time() < deadline:
            started = time.time()
            frame = self.frame_fn()
            if frame is None:
                break
            ts = time.time()
            self.frames += 1
            idx = self.frames
            small = cv2.resize(frame, self.frame_size, interpolation=cv2.INTER_AREA)
            cv2.imwrite(str(self.out_dir / "frames" / f"{idx:04d}.jpg"), small)
            row: dict = {"idx": idx, "ts": round(ts, 3)}
            if self.strip_height and idx % self.strip_every == 0:
                strip = frame[: self.strip_height, :]
                name = f"{idx:04d}.jpg"
                cv2.imwrite(str(self.out_dir / "strips" / name), strip)
                row["strip"] = name
            self._append("frames.jsonl", row)
            for event in self.key_events():
                self._append("keys.jsonl", event)

            if self._threads:
                try:
                    self._queue.put_nowait((frame, ts))
                except queue.Full:
                    try:
                        self._queue.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        self._queue.put_nowait((frame, ts))
                    except queue.Full:
                        pass

            remain = period - (time.time() - started)
            if remain > 0:
                time.sleep(remain)
        return self.stop()
