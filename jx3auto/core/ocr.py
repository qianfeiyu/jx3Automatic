"""共享 OCR：一个缓存的 RapidOCR 引擎 + 「按文字找位置」。

为什么单独提出来：goto_point、death、click_text、clear_snow、shenxing 各自
都写了一份「初始化一次 + 认文字」的样板，RapidOCR 每次 new 约 1 秒，值得统一。
而且模板匹配对「文字标题」会漂（shenxing 的 panel_title 已经堆到 old4），
OCR 认文字反而稳定（「神行足迹」实测 1.00 分）。

用法：
    from jx3auto.core.ocr import find_text, has_text, ocr_texts
    center = find_text(frame, "神行足迹", region=(0, 0, 2560, 150))
"""

from __future__ import annotations

import numpy as np

_OCR = None


def engine():
    """RapidOCR 引擎（进程内只初始化一次）。"""
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR = RapidOCR()
    return _OCR


def ocr_texts(frame: np.ndarray, region: tuple[int, int, int, int] | None = None):
    """返回 [(text, (cx, cy)), ...]。region=(x, y, w, h) 时只裁那块（更快更准）。

    只认「检测模式」的结果（row = [box, text, score]），识别模式（[text, score]）
    没有坐标，跳过。
    """
    if frame is None or getattr(frame, "size", 0) == 0:
        return []
    crop = frame
    ox = oy = 0
    if region is not None:
        x, y, w, h = (int(v) for v in region)
        crop = frame[y : y + h, x : x + w]
        ox, oy = x, y
    try:
        result, _ = engine()(crop)
    except Exception:  # noqa: BLE001 - OCR 挂了就当没找到，别卡住主流程
        return []
    out: list[tuple[str, tuple[int, int]]] = []
    for row in result or []:
        if len(row) < 2:
            continue
        box, text = row[0], str(row[1])
        if not (isinstance(box, (list, tuple)) and len(box) >= 4):
            continue
        if not all(isinstance(p, (list, tuple)) and len(p) == 2 for p in box):
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        cx = int(sum(xs) / len(xs)) + ox
        cy = int(sum(ys) / len(ys)) + oy
        out.append((text, (cx, cy)))
    return out


def find_text(
    frame: np.ndarray,
    text: str,
    region: tuple[int, int, int, int] | None = None,
    *,
    exact: bool = False,
):
    """找文字，返回其中心 (cx, cy)，找不到返回 None。

    exact=False 是「包含」；exact=True 是「整段相等」——比如「确定」按钮要整段
    等于「确定」，否则会先命中「你确定要去纯阳吗」这句问句（2026-12-05 实测）。
    """
    for got, center in ocr_texts(frame, region):
        if (got == text) if exact else (text in got):
            return center
    return None


def has_text(frame: np.ndarray, text: str, region: tuple[int, int, int, int] | None = None) -> bool:
    return find_text(frame, text, region) is not None
