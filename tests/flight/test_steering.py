"""视觉伺服转向。"""

from __future__ import annotations

from jx3auto.features.flight.steering import offset, turn_pixels


def test_offset_center_is_zero():
    assert offset((1230, 500, 100, 100), 2560) == 0.0


def test_offset_left_and_right():
    left = offset((300, 500, 100, 100), 2560)
    right = offset((2200, 500, 100, 100), 2560)
    assert left is not None and right is not None
    assert left < -0.5 and right > 0.5


def test_offset_none_box():
    assert offset(None, 2560) is None
    assert offset((0, 0, 10, 10), 0) is None


def test_turn_pixels_deadzone():
    assert turn_pixels(0.0) == 0
    assert turn_pixels(0.03) == 0
    assert turn_pixels(-0.04) == 0


def test_turn_pixels_sign_and_clamp():
    assert turn_pixels(0.5) > 0      # 目标在右 → 往右转（正像素）
    assert turn_pixels(-0.5) < 0
    assert turn_pixels(5.0) == 600   # 上限
    assert turn_pixels(-5.0) == -600

def test_deg_to_ms_matches_calibration():
    from jx3auto.features.flight.steering import deg_to_ms, turn_key_for

    # 2026-11-22 复测：120ms 转 10~38 度（中位 24）→ 约 200 度/秒，单次波动 ±50%
    # 所以只断言「量级对」，别把粗调当成瞄准：精确转向走 align.align_bearing
    assert 300 <= deg_to_ms(75) <= 500
    assert 400 <= deg_to_ms(90) <= 600
    assert turn_key_for(-30) == "["   # 负角度=逆时针=左转
    assert turn_key_for(30) == "]"    # 正角度=顺时针=右转


def test_turn_degrees_deadzone_and_limit():
    from jx3auto.features.flight.steering import turn_degrees

    assert turn_degrees(0.0) == 0.0
    assert turn_degrees(0.03) == 0.0
    assert turn_degrees(1.0) == 45.0
    assert turn_degrees(-1.0) == -45.0
