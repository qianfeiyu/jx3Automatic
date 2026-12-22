"""回放时间线裁剪的纯逻辑单测（trim_tail 时长语义）。"""

from __future__ import annotations

from jx3auto.features.flight.replay import trim_tail


def _route(duration=10.0):
    return {
        "duration": duration,
        "timeline": [
            {"dt": 0.0, "key": "w", "down": True},
            {"dt": 1.0, "key": "w", "down": False},
        ],
        "track": [(0.0, 0.0, 0.0), (5.0, 100.0, 100.0), (6.0, 120.0, 100.0), (9.0, 200.0, 100.0)],
        "held": [],
    }


def test_trim_tail_duration_is_the_requested_end():
    """末尾那段没有按键事件时，回放时长仍应是裁剪后的 end，不能缩到最后一次按键。

    2026-12-22 实测：仰天池航线 end=39.378 但最后一个键在 37.342，
    duration 被算成 37.342，角色还在空中滑行就松手，前冲掉崖摔死。
    """
    trimmed = trim_tail(_route(), 4.0)  # end = 6.0
    assert trimmed["duration"] == 6.0
    assert trimmed["track"][-1][0] <= 6.0
    assert all(row["dt"] <= 6.0 for row in trimmed["timeline"])


def test_trim_tail_releases_leftover_keys_within_end():
    route = {
        "duration": 10.0,
        "timeline": [{"dt": 0.0, "key": "w", "down": True}],
        "track": [(0.0, 0.0, 0.0)],
        "held": ["w"],
    }
    trimmed = trim_tail(route, 2.0)  # end = 8.0
    assert trimmed["duration"] == 8.0
    ups = [row for row in trimmed["timeline"] if row["key"] == "w" and not row["down"]]
    assert ups and ups[-1]["dt"] <= 8.0
    assert not trimmed["held"]
