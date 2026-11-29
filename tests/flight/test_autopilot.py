"""执行器状态机：按不按、重不重按、落地怎么判。"""

from __future__ import annotations

from jx3auto.features.flight.autopilot import Autopilot

TABLE = {"by_state": {"2:3": {"n": 10, "median": 0.3, "p25": 0.2, "p75": 0.4}}, "by_stage": {"2": {"n": 10, "median": 0.3}}}


def test_first_press_happens_immediately():
    auto = Autopilot(TABLE, min_wait=1.2)
    assert auto.update(2, 3, 0.0) == "press"


def test_waits_min_wait_between_presses():
    auto = Autopilot(TABLE, min_wait=1.2, allow_retry=False)
    auto.update(2, 3, 0.0)
    auto.on_press(0.0)
    assert auto.update(2, 3, 0.5) == "wait"
    assert auto.update(2, 3, 1.3) == "press"


def test_retry_when_segment_does_not_advance():
    auto = Autopilot(TABLE, min_wait=0.4, allow_retry=True)
    auto.update(2, 3, 0.0)
    auto.on_press(0.0)
    assert auto.update(2, 3, 1.0) == "retry"  # 过了校验窗口还没前进 → 重按


def test_no_retry_when_disabled():
    auto = Autopilot(TABLE, min_wait=0.4, allow_retry=False)
    auto.update(2, 3, 0.0)
    auto.on_press(0.0)
    assert auto.update(2, 3, 1.0) == "press"  # 不重按，但已过 min_wait 就正常按


def test_segment_advance_clears_pending():
    auto = Autopilot(TABLE, min_wait=0.4, allow_retry=True)
    auto.update(2, 3, 0.0)
    auto.on_press(0.0)
    assert auto.update(2, 4, 0.3) == "wait"  # 段位前进 → 清掉校验，只等 min_wait
    assert auto.update(2, 4, 0.5) == "press"


def test_landing_reported():
    auto = Autopilot(TABLE)
    auto.update(2, 3, 0.0)
    assert auto.update(0, 0, 0.5) == "landed"
    assert auto.update(0, 0, 0.9) == "idle"
