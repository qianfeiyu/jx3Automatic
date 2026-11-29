"""读取底部「距离」数字（OCR）。"""

from __future__ import annotations

import re

import cv2
import numpy as np

_ENGINE = None


def _engine():
    global _ENGINE
    if _ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _ENGINE = RapidOCR()
    return _ENGINE


def read_distance(frame: np.ndarray) -> float | None:
    """在底部中央区域 OCR 距离（形如 67.7 / 3.9）。找不到返回 None。"""
    h, w = frame.shape[:2]
    crop = frame[int(h * 0.70) : int(h * 0.85), int(w * 0.30) : int(w * 0.70)]
    result, _ = _engine()(crop)
    if not result:
        return None
    for _box, text, _score in result:
        m = re.search(r"(\d+(?:\.\d+)?)", str(text))
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                continue
    return None
