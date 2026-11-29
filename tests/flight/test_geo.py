"""纯坐标飞行控制器。"""

from __future__ import annotations

from jx3auto.features.flight.geo import ProgressTracker, height_gap_meters, horizontal


def test_progress_tracker_basics():
    tracker = ProgressTracker(window=3.0, min_change_ratio=0.02)
    tracker.update(0.0, 1000.0)
    assert tracker.start_dh == 1000.0
    tracker.update(1.0, 800.0)
    assert abs(tracker.progress - 0.2) < 1e-6
    tracker.update(2.0, 200.0)
    assert abs(tracker.progress - 0.8) < 1e-6


def test_progress_tracker_stalled():
    tracker = ProgressTracker(window=3.0, min_change_ratio=0.02)
    for t, dh in [(0.0, 1000.0), (1.0, 500.0), (2.0, 400.0), (2.9, 398.0), (3.1, 397.0)]:
        tracker.update(t, dh)
    assert tracker.stalled(3.1) is True


def test_progress_tracker_not_stalled_when_moving():
    tracker = ProgressTracker(window=3.0, min_change_ratio=0.02)
    for t, dh in [(0.0, 1000.0), (1.0, 800.0), (2.0, 600.0), (3.0, 400.0), (3.2, 350.0)]:
        tracker.update(t, dh)
    assert tracker.stalled(3.2) is False


def test_horizontal_and_height():
    assert horizontal((0, 0), (300, 400)) == 500.0

    class C:
        z = 1_200_000

    assert height_gap_meters(C(), {"z": 1_150_000}) == 50.0
