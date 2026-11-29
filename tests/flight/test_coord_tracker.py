"""坐标跟踪器：必须能跟上「一直在动」的角色。

2026-11-22 摔死事故的根因之一就在这里：旧实现用「最近 5 次取众数」，
飞行时每次读数都是新坐标，众数永远只有 1 次 → 一直返回 None → 飞行循环
以为「读不到坐标」，最后瞎飞摔死。
"""

from __future__ import annotations

import pytest

import jx3auto.features.flight.coords as coords_mod
from jx3auto.features.flight.coords import Coord, CoordTracker


def make(x: float, y: float, z: float, ts: float) -> Coord:
    return Coord(x, y, z, ts)


@pytest.fixture
def fake_reads(monkeypatch):
    """让 read_coords 依次吐出手给的坐标（None 表示这一帧读不到）。"""

    def install(values):
        seq = iter(values)

        def fake(_frame=None):
            try:
                return next(seq)
            except StopIteration:
                return None

        monkeypatch.setattr(coords_mod, "read_coords", fake)

    return install


def test_tracker_follows_continuous_motion(fake_reads):
    """一路匀速前进（每次读数都不同）也必须给得出坐标。"""
    frames = [make(25000.0 + i * 250.0, 17000.0, 1159360.0, i * 0.2) for i in range(12)]
    fake_reads(frames)
    tracker = CoordTracker()
    got = [tracker.feed(lambda: None) for _ in frames]
    assert all(g is not None for g in got), "匀速前进时每一步都应有坐标"
    assert got[-1].x == frames[-1].x


def test_tracker_rejects_impossible_jump_but_keeps_going(fake_reads):
    fake_reads(
        [
            make(25000.0, 17000.0, 1159360.0, 0.0),
            make(125000.0, 17000.0, 1159360.0, 0.2),   # OCR 把地图编号的 1 粘到 x 上
            make(25250.0, 17000.0, 1159360.0, 0.4),
        ]
    )
    tracker = CoordTracker()
    first = tracker.feed(lambda: None)
    jumped = tracker.feed(lambda: None)
    recovered = tracker.feed(lambda: None)
    assert first is not None and first.x == 25000.0
    assert jumped is not None and jumped.x == 25000.0, "100000 单位的跳变必须被拒"
    assert recovered is not None and recovered.x == 25250.0, "拒绝之后必须能继续跟"


def test_tracker_allows_fast_but_plausible_flight(fake_reads):
    # 1250 单位/秒（实测轻功速度），间隔 0.3 秒 → 375 单位
    fake_reads(
        [
            make(25000.0, 17000.0, 1159360.0, 0.0),
            make(25375.0, 17000.0, 1159360.0, 0.3),
        ]
    )
    tracker = CoordTracker()
    tracker.feed(lambda: None)
    fast = tracker.feed(lambda: None)
    assert fast is not None and fast.x == 25375.0


def test_tracker_reports_stale_after_misses(fake_reads):
    fake_reads([make(25000.0, 17000.0, 1159360.0, 0.0), None, None, None])
    tracker = CoordTracker(stale_after=2)
    assert tracker.feed(lambda: None) is not None
    assert tracker.feed(lambda: None) is not None, "第 1 次失败：仍给上一次可信值"
    assert tracker.feed(lambda: None) is None, "第 2 次失败：承认现在没有坐标"
