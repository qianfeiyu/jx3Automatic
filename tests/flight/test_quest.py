"""路引距离解析与所需高度。"""

from __future__ import annotations

import pytest

from jx3auto.features.flight.quest import height_needed, parse_distance


@pytest.mark.parametrize(
    "text,expected",
    [
        ("距离目标 356 尺", 356.0),
        ("目标距离：1,356尺", 1356.0),
        ("356 尺", 356.0),
        ("距离 42", 42.0),
        ("江湖资历：89815", None),
        ("", None),
    ],
)
def test_parse_distance(text, expected):
    assert parse_distance(text) == expected


def test_height_needed_grows_with_distance():
    near = height_needed(100, glide_ratio=3.0)
    far = height_needed(300, glide_ratio=3.0)
    assert far > near
    assert round(near, 1) == 38.3  # 100/3*1.15


def test_height_needed_requires_positive_ratio():
    with pytest.raises(ValueError):
        height_needed(100, glide_ratio=0)
