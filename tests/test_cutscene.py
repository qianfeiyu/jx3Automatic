"""过场对话检测：UI 隐藏特征 + 字幕 OCR（OCR 用 monkeypatch 替身）。"""

from __future__ import annotations

import numpy as np

from jx3auto.features.flight import cutscene


def _frame(ui_visible: bool) -> np.ndarray:
    frame = np.full((1351, 2560, 3), 30, dtype=np.uint8)   # 暗色 → 无饱和
    if ui_visible:
        h, w = frame.shape[:2]
        x0, y0, x1, y1 = cutscene.SKILLBAR_BOX
        frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)] = (60, 200, 250)  # 高饱和彩色
    return frame


def test_ui_hidden_detected_by_skillbar_saturation():
    assert cutscene._ui_hidden(_frame(ui_visible=False)) is True
    assert cutscene._ui_hidden(_frame(ui_visible=True)) is False


def test_subtitle_text_needs_long_chinese_line(monkeypatch):
    monkeypatch.setattr(
        "jx3auto.core.ocr.ocr_texts",
        lambda frame, region=None: [("玄唐和尚", (1, 1)), ("释门道家，殊途同归。贫僧为赴南华盛会而来", (2, 2))],
    )
    assert cutscene.subtitle_text(_frame(False)).startswith("释门道家")
    monkeypatch.setattr("jx3auto.core.ocr.ocr_texts", lambda frame, region=None: [("F1", (1, 1))])
    assert cutscene.subtitle_text(_frame(False)) == ""


def test_in_cutscene_requires_hidden_ui_and_subtitle(monkeypatch):
    monkeypatch.setattr(
        "jx3auto.core.ocr.ocr_texts",
        lambda frame, region=None: [("释门道家，殊途同归。贫僧为赴南华盛会而来", (2, 2))],
    )
    assert cutscene.in_cutscene(_frame(False)) is True
    assert cutscene.in_cutscene(_frame(True)) is False


def test_skip_cutscene_does_not_press_when_ui_visible(monkeypatch):
    monkeypatch.setattr(
        "jx3auto.core.ocr.ocr_texts",
        lambda frame, region=None: [("释门道家，殊途同归。贫僧为赴南华盛会而来", (2, 2))],
    )

    class Keys:
        count = 0

        def press(self, *a, **k):
            Keys.count += 1

    assert cutscene.skip_cutscene(lambda: _frame(True), Keys()) == 0
    assert Keys.count == 0
