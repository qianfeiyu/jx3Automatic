"""控制器：把高度差翻译成按键建议。"""

from __future__ import annotations

from jx3auto.features.flight.planner import advise, estimate_presses, load_table

TABLE = {
    (1, 4): {"median": 1.9, "n": 43},
    (1, 5): {"median": 2.4, "n": 39},
    (1, 6): {"median": -5.4, "n": 15},
    (2, 2): {"median": 8.4, "n": 12},
    (2, 3): {"median": 0.5, "n": 16},
    (2, 4): {"median": 6.2, "n": 13},
    (2, 5): {"median": -16.8, "n": 14},
}


def test_estimate_presses_uses_segment_rate():
    # 差 12 米、S5 每次 +2.4 → 5 次
    assert estimate_presses(TABLE, 12.0, 1, 5) == 5
    # 差 -16 米、T5 每次 -16.8 → 1 次
    assert estimate_presses(TABLE, -16.0, 2, 5) == 1


def test_hold_when_close():
    advice = advise(TABLE, 1.5, 1, 5)
    assert advice.action == "hold"
    assert advice.presses == 0


def test_level_flight_segment_does_not_gain_height():
    # T3 平飞 +0.5 米，视作不动高度：应该建议换到同层涨得最多的 T2，再按到位
    advice = advise(TABLE, 10.0, 2, 3)
    assert advice.action == "press"
    assert advice.presses >= 2
    assert "2 段" in advice.reason


def test_wrong_direction_switches_segment_first():
    # 要往上却在下降段（S6 -5.4）：先按到 S5，再按到位（1 + round(8/2.4) = 4）
    advice = advise(TABLE, 8.0, 1, 6)
    assert advice.action == "press"
    assert advice.presses == 4
    assert "5 段" in advice.reason


def test_shift_suggested_when_tier1_stage_flat():
    advice = advise(TABLE, 20.0, 1, 9)  # 没有数据的段位
    assert advice.action in ("shift", "press")


def test_load_table_from_disk(tmp_path):
    path = tmp_path / "t.json"
    path.write_text('{"1:5": {"n": 10, "median": 2.4}}', encoding="utf-8")
    table = load_table(path)
    assert table[(1, 5)]["median"] == 2.4

