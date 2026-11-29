"""路引教练的分档建议。"""

from __future__ import annotations

from jx3auto.features.flight.coach import advise


def test_far_keeps_altitude():
    assert "保持高度" in advise(900.0)


def test_mid_prepares_descent():
    assert "准备下降" in advise(500.0)


def test_near_should_descend():
    # 阈值按实测校准：主人在 469 尺就到达高度峰值并开始下降
    assert "该降了" in advise(380.0)


def test_arrived():
    assert "到目标了" in advise(20.0)


def test_marker_missing():
    assert "没看到路引" in advise(None)
