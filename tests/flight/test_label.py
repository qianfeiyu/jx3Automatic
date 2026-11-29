"""标注：坐标重采样与缺口标记。"""

from __future__ import annotations

import math

from jx3auto.features.flight.coords import Coord
from jx3auto.features.flight.label import align_coords


def test_align_resamples_with_interpolation():
    cs = [Coord(0.0, 0.0, 0.0, 1.0), Coord(10.0, 0.0, 0.0, 1.1), Coord(10.0, 0.0, 0.0, 2.0)]
    out = align_coords(cs, 1.0, 2.0, hz=10)
    assert len(out) == 11
    assert out[0] is not None and math.isclose(out[0].x, 0.0)
    assert out[1] is not None and math.isclose(out[1].x, 10.0)
    assert out[10] is not None and math.isclose(out[10].x, 10.0)


def test_align_marks_long_gap_as_none():
    cs = [Coord(0.0, 0.0, 0.0, 1.0), Coord(10.0, 0.0, 0.0, 2.0)]
    out = align_coords(cs, 1.0, 2.0, hz=10)
    # 1.0 与 2.0 之间没有采样点，缺口 > 500ms
    assert out[0] is not None and out[10] is not None
    assert any(c is None for c in out[2:9])


def test_align_empty_input():
    assert align_coords([], 0.0, 1.0, hz=10) == []
