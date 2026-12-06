"""屏幕坐标：按固定区域识别「当前位置」文字。"""

from __future__ import annotations

import numpy as np

from jx3auto.features.flight.coord_screen import ScreenCoordReader, crop_region


def test_crop_region_clamps():
    frame = np.zeros((100, 200, 3), dtype=np.uint8)
    assert crop_region(frame, (10, 20, 50, 30)).shape[:2] == (30, 50)
    assert crop_region(frame, (150, 90, 100, 100)).shape[:2] == (10, 50)
    assert crop_region(frame, None) is frame


def test_read_parses_three_numbers():
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=lambda _img: "X:25193 Y:17689 Z:1159360")
    frame = np.zeros((20, 40, 3), dtype=np.uint8)
    coord = reader.read(frame)
    assert coord is not None
    assert (coord.x, coord.y, coord.z) == (25193.0, 17689.0, 1159360.0)


def test_read_returns_none_on_garbage():
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=lambda _img: "位置 未知")
    frame = np.zeros((20, 40, 3), dtype=np.uint8)
    assert reader.read(frame) is None


def test_map_id_prefix_is_stripped():
    """界面是「[7]25193,17689,1159360」，[7] 是地图编号不是坐标。"""
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=lambda _img: "[7]25193,17689,1159360")
    frame = np.zeros((20, 40, 3), dtype=np.uint8)
    coord = reader.read(frame)
    assert coord is not None
    assert (coord.x, coord.y, coord.z) == (25193.0, 17689.0, 1159360.0)


def test_ocr_receives_scaled_crop():
    seen = {}

    def fake(img):
        seen["shape"] = img.shape
        return "1 2 3"

    reader = ScreenCoordReader((0, 0, 20, 10), scale=2.0, ocr_fn=fake)
    reader.read(np.zeros((100, 100, 3), dtype=np.uint8))
    assert seen["shape"][:2] == (20, 40)


def test_reader_from_config_requires_region():
    from jx3auto.features.flight.coord_screen import reader_from_config

    assert reader_from_config({}) is None
    # 现在不再要求写死 region：只给 scale 也返回 reader（精确框由检测模式锁定）
    reader = reader_from_config({"coord_screen": {"scale": 3.0}})
    assert reader is not None and reader.region is None and reader.scale == 3.0
    reader = reader_from_config({"coord_screen": {"region": [1, 2, 3, 4], "scale": 3}})
    assert reader is not None and reader.region == (1, 2, 3, 4) and reader.scale == 3.0


class _MutableOCR:
    """OCR 桩：text 可以随时改，模拟同一区域前后两帧的不同识别结果。"""

    def __init__(self, text: str) -> None:
        self.text = text

    def __call__(self, _image) -> str:
        return self.text


def test_height_continuity_allows_big_change_after_long_gap():
    """快速下落时相邻读数隔得久，高度阈值要按时间放大。

    2026-11-22 摔死事故：固定 25 米阈值 + _last 不更新 → 一连串拒收 → 导航彻底瞎掉。
    """
    ocr = _MutableOCR("25193,17689,1159360")
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=ocr)
    frame = np.zeros((20, 40, 3), dtype=np.uint8)

    first = reader.read(frame)
    assert first is not None and first.z == 1159360.0

    # 人为制造 0.8 秒的时间间隔，再掉 29 米
    reader._last = first._replace(ts=first.ts - 0.8)
    ocr.text = "25193,17689,1130000"
    second = reader.read(frame)
    assert second is not None, "0.8 秒掉 29 米应当被接受"
    assert second.z == 1130000.0


def test_height_continuity_still_rejects_same_frame_transposition():
    """同一个瞬间的转置噪声（34 米）仍要挡住。"""
    ocr = _MutableOCR("25193,17689,1159360")
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=ocr)
    frame = np.zeros((20, 40, 3), dtype=np.uint8)

    assert reader.read(frame) is not None
    ocr.text = "25193,17689,1193609"
    assert reader.read(frame) is None


def test_reader_reset_clears_lock():
    """锁错框时必须能重置，否则每次读到的都是「稳定但错误」的坐标。

    2026-11-29 实测：人明明在若兰旁边，连读 8 次都是 558 尺外的假坐标，
    多次采样取众数完全无效（错误是稳定的）。
    """
    from jx3auto.features.flight.coord_screen import ScreenCoordReader

    reader = ScreenCoordReader()
    reader.region = (100, 200, 300, 40)
    reader._last = None
    reader.reset()
    assert reader.region is None


def test_continuity_applies_even_in_detect_path():
    """截断残值 24762→4762 差 20000 单位，检测路径（ignore_continuity）也要挡。"""
    from jx3auto.features.flight.coords import Coord
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=lambda _img: "")
    reader._last = Coord(24762.0, 12443.0, 1159104.0, ts=1790000000.0)
    reader._last_digits = reader._coord_digits(reader._last)
    # 同一时刻的截断残值：差 20000 单位，即使 ignore_continuity=True 也要拒
    glitch = Coord(4762.0, 12443.0, 1159104.0, ts=1790000000.1)
    assert reader._accept(glitch, ignore_continuity=True) is None


def test_stale_last_allows_fresh_read_in_detect_path():
    """上一帧超过 5 秒（重新检测），ignore_continuity 应允许从头接受。"""
    from jx3auto.features.flight.coords import Coord
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=lambda _img: "")
    reader._last = Coord(24762.0, 12443.0, 1159104.0, ts=1790000000.0)
    fresh = Coord(36000.0, 40000.0, 1159104.0, ts=1790000010.0)  # 10 秒后、飞了很远
    assert reader._accept(fresh, ignore_continuity=True) is not None


def test_tolerant_does_not_trim_a_normal_five_digit_y():
    """12491（5 位）不能被当成「粘连前缀」裁成 2491。"""
    from jx3auto.features.flight.coords import Coord, parse_coord_tolerant
    hint = Coord(24828.0, 1249.0, 1159104.0, ts=0.0)  # 被污染的 hint
    got = parse_coord_tolerant("24828,12491,1159104", hint)
    assert got is not None and got.y == 12491


def test_tolerant_still_trims_a_glued_prefix():
    """真正粘连时（6 位）仍要能裁出正确值。"""
    from jx3auto.features.flight.coords import parse_coord_tolerant
    assert parse_coord_tolerant("24828,712491,1159104", None).y == 12491
    assert parse_coord_tolerant("824828,12491,1159104", None).x == 24828


def test_truncated_value_is_rejected_when_digits_drop_and_far():
    """12491→1249：位数变少且离得远，必须拒收。"""
    from jx3auto.features.flight.coords import Coord
    reader = ScreenCoordReader((0, 0, 40, 20), ocr_fn=lambda _img: "")
    good = Coord(24828.0, 12491.0, 1159104.0, ts=1790000000.0)
    reader._last = good
    reader._last_digits = reader._coord_digits(good)
    truncated = Coord(24828.0, 1249.0, 1159104.0, ts=1790000000.4)
    assert reader._accept(truncated) is None
