"""阶段字：文本解析与模板匹配。"""

from __future__ import annotations

import cv2
import numpy as np

from jx3auto.features.flight.stage import (
    STAGE_ERJI,
    STAGE_NONE,
    STAGE_OTHER,
    STAGE_YIJI,
    StageReader,
    crop_band,
    parse_stage_text,
)


def test_parse_yaoyaoyou_segments():
    # 一级的「N段」是第 3~6 段：一段=S3、二段=S4、三段=S5、四段=S6
    assert parse_stage_text("逍遥游·一段").seg == 3
    assert parse_stage_text("逍遥游·二段").seg == 4
    info = parse_stage_text("逍遥游·三段")
    assert info is not None and info.stage == STAGE_YIJI and info.seg == 5


def test_parse_yaoyaoyou_named_stages():
    # 疾跑段 / 纵跃段不编号，分别是 S1、S2
    assert parse_stage_text("逍遥游·疾跑段").seg == 1
    assert parse_stage_text("逍遥游·纵跃段").seg == 2


def test_parse_heyi_segments():
    info = parse_stage_text("鹤意 5 段")
    assert info is not None and info.stage == STAGE_ERJI and info.seg == 5


def test_parse_dash_and_jump():
    assert parse_stage_text("疾跑段").stage == STAGE_OTHER
    assert parse_stage_text("纵跃段").stage == STAGE_OTHER


def test_parse_ignores_unrelated_text():
    assert parse_stage_text("江湖资历：89815") is None
    assert parse_stage_text("") is None


def test_crop_band_clamps():
    frame = np.zeros((100, 50, 3), dtype=np.uint8)
    assert crop_band(frame, (10, 40)).shape[0] == 30
    assert crop_band(frame, (90, 500)).shape[0] == 10
    assert crop_band(frame, None) is frame


def _patterned(height: int = 40, width: int = 90) -> np.ndarray:
    """确定性的金色花纹图（模板会先转成金色掩膜，所以必须用金色画）。"""
    rng = np.random.default_rng(7)
    canvas = np.full((height, width, 3), 20, dtype=np.uint8)
    for _ in range(6):
        y = int(rng.integers(0, max(1, height - 8)))
        x = int(rng.integers(0, max(1, width - 8)))
        canvas[y : y + 6, x : x + 6] = (60, 190, 250)  # BGR 金色
    return canvas


def _frame_with(tpl: np.ndarray, y: int = 60, x: int = 700, size=(200, 900)) -> np.ndarray:
    frame = np.full((size[0], size[1], 3), 20, dtype=np.uint8)
    frame[y : y + tpl.shape[0], x : x + tpl.shape[1]] = tpl
    return frame


def test_template_hit(tmp_path):
    tpl = _patterned()
    cv2.imwrite(str(tmp_path / "s1_yaoyaoyou.png"), tpl)
    reader = StageReader(tmp_path, region=(0, 200), allow_ocr=False)
    info = reader.read(_frame_with(tpl))
    assert info.stage == STAGE_YIJI
    assert info.src == "template"
    assert info.score > 0.9


def test_template_miss_outside_region(tmp_path):
    tpl = _patterned()
    cv2.imwrite(str(tmp_path / "s1_yaoyaoyou.png"), tpl)
    reader = StageReader(tmp_path, region=(0, 100), allow_ocr=False)
    info = reader.read(_frame_with(tpl, y=140))  # 花纹在条带之外
    assert info.stage == STAGE_NONE
    assert info.src == "none"


def test_no_templates_no_ocr_is_none(tmp_path):
    reader = StageReader(tmp_path, region=(0, 200), allow_ocr=False)
    assert reader.templates == []
    assert reader.read(_frame_with(_patterned())).stage == STAGE_NONE
