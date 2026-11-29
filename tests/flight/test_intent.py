"""意图判定与坐标清洗。"""

from __future__ import annotations

from jx3auto.features.flight.coords import filter_jumps, parse_coord_tolerant
from jx3auto.features.flight.intent import Mode, decide


def test_climb_when_below_target():
    decision = decide((0, 0, 100.0), (0, 0, 140.0))
    assert decision.mode is Mode.CLIMB
    assert decision.height_error == 40.0
    assert decision.want_tier2 is True  # 差 40 米，值得进二级


def test_level_when_close_to_target_height():
    decision = decide((0, 0, 120.0), (500, 0, 122.0))
    assert decision.mode is Mode.LEVEL
    assert decision.want_tier2 is False


def test_descend_when_above_target():
    decision = decide((0, 0, 200.0), (0, 0, 120.0))
    assert decision.mode is Mode.DESCEND


def test_land_near_target():
    decision = decide((10, 10, 100.0), (0, 0, 100.0))
    assert decision.mode is Mode.LAND


def test_small_climb_does_not_need_tier2():
    decision = decide((0, 0, 100.0), (500, 0, 110.0))
    assert decision.mode is Mode.CLIMB
    assert decision.want_tier2 is False  # 只差 10 米，一级够了


def test_filter_drops_bad_altitude():
    rows = [
        {"x": 1000, "y": 1000, "z": 1_200_000, "ts": 1.0},
        {"x": 1100, "y": 1000, "z": 1_200_500, "ts": 1.1},
        {"x": 1200, "y": 1000, "z": 275_521_208_399, "ts": 1.2},  # OCR 拼串
        {"x": 1300, "y": 1000, "z": 224_659, "ts": 1.3},          # 少了一位，跳变过大
        {"x": 1400, "y": 1000, "z": 1_201_000, "ts": 1.4},
    ]
    cleaned = filter_jumps(rows)
    assert [round(r["z"]) for r in cleaned] == [1_200_000, 1_200_500, 1_201_000]


def test_filter_keeps_first_rows():
    rows = [{"x": i * 100, "y": 0, "z": 1_000_000 + i * 100, "ts": i * 0.1} for i in range(5)]
    assert len(filter_jumps(rows)) == 5

def test_tolerant_parse_handles_ui_text_prefix():
    # 实测「阵营攻防战」倒计时的「战」字和地图编号会粘在坐标前面
    coord = parse_coord_tolerant("战7176284.641391184512")
    assert coord is not None
    assert (coord.x, coord.y, coord.z) == (176284, 64139, 1184512)
