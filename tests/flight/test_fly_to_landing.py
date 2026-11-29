"""落点判定与飞行预算：2026-11-22 摔死事故的回归测试。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import fly_to  # noqa: E402


def test_release_when_inside_line_without_speed():
    assert fly_to.should_release(500.0, speed=None)
    assert fly_to.should_release(fly_to.landing_line(None), speed=None)
    assert not fly_to.should_release(fly_to.landing_line(None) + 10.0, speed=None)


def test_landing_line_scales_with_speed():
    """快了就得早松手：松手线必须随接近速度上升。"""
    slow = fly_to.landing_line(400.0)
    fast = fly_to.landing_line(1400.0)
    assert fast > slow > 0
    # 1400 单位/秒 × (1.0 滑行 + 0.45 滞后) ≈ 2030 单位
    assert 1900 <= fast <= 2200


def test_landing_line_has_floor_at_low_speed():
    assert fly_to.landing_line(0.0) == fly_to.LAND_AT_MIN
    assert fly_to.landing_line(150.0) == fly_to.LAND_AT_MIN


def test_release_uses_current_speed():
    """同一段距离，速度高时要已经松手，速度低时还可以继续飞。"""
    dh = 1800.0
    assert fly_to.should_release(dh, speed=1400.0)
    assert not fly_to.should_release(dh, speed=300.0)


def test_negative_speed_does_not_lower_line():
    assert not fly_to.should_release(fly_to.LAND_AT_MIN + 100.0, speed=-2000.0)


def test_lead_advances_release():
    dh = fly_to.landing_line(1200.0) + 300.0
    assert not fly_to.should_release(dh, speed=1200.0, lead=0.0)
    assert fly_to.should_release(dh, speed=1200.0, lead=0.5)


def test_flight_budget_is_capped_by_distance():
    # 74 尺 ≈ 4800 单位：按 1250 单位/秒 估，1.5 倍余量 + 2.5 秒 ≈ 8.3 秒
    budget = fly_to.flight_budget(4800.0, 60.0)
    assert 7.0 <= budget <= 10.0
    # 用户给的秒数更小时不会被放大
    assert fly_to.flight_budget(4800.0, 3.0) == 3.0


def test_flight_budget_never_unbounded():
    # 距离极远时仍受 --seconds 约束，不会变成「一直飞」
    assert fly_to.flight_budget(10_000_000.0, 25.0) == 25.0


def test_landing_line_capped_for_short_flights():
    """40~50 尺的短程不能被高速松手线整体吃掉。"""
    # 速度很高、距离又短：松手线最多是起飞距离的 60%
    line = fly_to.landing_line(3000.0, start_distance=3000.0)
    assert line <= 3000.0 * fly_to.LAND_AT_CAP_RATIO + 1e-6
    assert line >= fly_to.LAND_AT_MIN


def test_release_mid_flight_still_allowed_on_short_hop():
    # 48 尺 ≈ 3140 单位，刚起飞 3000 单位时报的距离不该立刻触发落地
    assert not fly_to.should_release(3000.0, speed=1500.0, start_distance=3140.0)
