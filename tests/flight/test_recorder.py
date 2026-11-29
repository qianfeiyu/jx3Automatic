"""采集器：帧、按键、坐标写入 episode 目录。"""

from __future__ import annotations

import json

import numpy as np

from jx3auto.features.flight.coords import Coord
from jx3auto.features.flight.recorder import FlightRecorder


def _frame(value: int) -> np.ndarray:
    return np.full((180, 320, 3), value, dtype=np.uint8)


def test_strips_saved_at_full_width(tmp_path):
    """strip_height>0 时，顶部条带按原分辨率另存一份（切阶段模板用）。"""
    big = np.zeros((540, 1280, 3), dtype=np.uint8)
    big[:200, :, :] = 90
    frames = iter([big])
    rec = FlightRecorder(
        frame_fn=lambda: next(frames, None),
        key_events=lambda: [],
        coord_fn=lambda: None,
        strip_height=200,
    )
    out = tmp_path / "ep"
    rec.start(out)
    rec.tick()
    rec.stop()
    strips = list((out / "strips").glob("*.jpg"))
    assert len(strips) == 1
    import cv2

    strip = cv2.imread(str(strips[0]))
    assert strip.shape[:2] == (200, 1280)
    row = json.loads((out / "frames.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["strip"] == "0001.jpg"


def test_tick_writes_frame_and_meta(tmp_path):
    frames = iter([_frame(0), _frame(40)])
    rec = FlightRecorder(
        frame_fn=lambda: next(frames, None),
        key_events=lambda: [],
        coord_fn=lambda: Coord(1.0, 2.0, 3.0, 10.0),
    )
    out = tmp_path / "ep"
    rec.start(out)
    assert rec.tick() is True
    assert rec.tick() is True
    assert rec.tick() is False  # 帧源耗尽
    meta = rec.stop()

    assert len(list((out / "frames").glob("*.jpg"))) == 2
    assert (out / "meta.json").exists()
    assert meta["frames"] == 2
    rows = [json.loads(x) for x in (out / "coords.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows and rows[0]["x"] == 1.0


def test_key_events_are_appended(tmp_path):
    frames = iter([_frame(0), _frame(40)])
    events = [{"t": 1.0, "key": "space", "down": True}]
    rec = FlightRecorder(
        frame_fn=lambda: next(frames, None),
        key_events=lambda: events,
        coord_fn=lambda: None,
    )
    out = tmp_path / "ep"
    rec.start(out)
    rec.tick()
    rec.stop()
    lines = (out / "keys.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and "space" in lines[0]


def test_static_frames_mark_invalid(tmp_path):
    frames = iter([_frame(0)] * 5)
    rec = FlightRecorder(
        frame_fn=lambda: next(frames, None),
        key_events=lambda: [],
        coord_fn=lambda: None,
    )
    out = tmp_path / "ep"
    rec.start(out)
    while rec.tick():
        pass
    meta = rec.stop()
    assert meta["invalid"] is True


def test_changing_frames_mark_valid(tmp_path):
    frames = iter([_frame(v) for v in (0, 50, 100, 150, 200)])
    rec = FlightRecorder(
        frame_fn=lambda: next(frames, None),
        key_events=lambda: [],
        coord_fn=lambda: None,
    )
    out = tmp_path / "ep"
    rec.start(out)
    while rec.tick():
        pass
    meta = rec.stop()
    assert meta["invalid"] is False


def test_coord_fn_receives_frame_when_it_takes_one(tmp_path):
    """截屏读坐标的通道要吃当前帧；无参函数仍然照旧。"""
    captured = {}

    def coord_fn(frame):
        captured["shape"] = frame.shape
        return Coord(1.0, 2.0, 3.0, 5.0)

    frames = iter([_frame(30)])
    rec = FlightRecorder(frame_fn=lambda: next(frames, None), key_events=lambda: [], coord_fn=coord_fn)
    out = tmp_path / "ep"
    rec.start(out)
    rec.tick()
    rec.stop()
    assert captured["shape"][:2] == (180, 320)
    rows = [json.loads(x) for x in (out / "coords.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["x"] == 1.0
