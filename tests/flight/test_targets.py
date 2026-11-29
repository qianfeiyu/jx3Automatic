"""目标点表与比例尺。"""

from __future__ import annotations

from jx3auto.features.flight.targets import (
    add_calibration,
    distance_to_target,
    horizontal_distance,
    load,
    record_target,
)


def test_record_and_distance(tmp_path):
    path = tmp_path / "t.json"
    record_target("任务A", (10000, 20000, 1150000), path=path)
    data = load(path)
    assert data["targets"]["任务A"]["x"] == 10000
    # 没有比例尺时算不出尺
    assert distance_to_target((10300, 20400, 1150000), "任务A", path=path) is None


def test_calibration_then_distance(tmp_path):
    path = tmp_path / "t.json"
    record_target("任务A", (10000, 20000, 1150000), path=path)
    # 300,400 → 水平 500 单位，对应 10 尺 → 50 单位/尺
    scale = add_calibration(500, 10, path=path)
    assert scale == 50.0
    assert distance_to_target((10300, 20400, 1150000), "任务A", path=path) == 10.0


def test_median_of_multiple_calibrations(tmp_path):
    path = tmp_path / "t.json"
    add_calibration(500, 10, path=path)   # 50
    add_calibration(600, 10, path=path)   # 60
    scale = add_calibration(700, 10, path=path)  # 70
    assert scale == 60.0


def test_horizontal_distance_ignores_height():
    assert horizontal_distance((0, 0, 1000), (300, 400, 99999)) == 500.0
