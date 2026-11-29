"""倒地检测：角色死了就不能再发指令。

2026-11-29 踩坑：回放末尾滑行冲下悬崖，角色重伤；但因为「死了也能读坐标」，
后面的步行逻辑把尸体当活人一路调度，日志里只看到「连续两步没转动」，完全看不出
真正原因（人已经躺了）。

这里用 OCR 认屏幕上的倒地字样，作为所有自动化动作的前置检查。
"""

from __future__ import annotations

import numpy as np

# 倒地时屏幕中下方出现的字样（重生面板）
DOWN_WORDS = ("重伤", "原地疗伤", "回营地休息", "复活")

_OCR = None


def _ocr():
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR = RapidOCR()
    return _OCR


def is_downed(frame: np.ndarray) -> bool:
    """截图中下部出现倒地字样 → True。

    只裁中下区域（重生面板的位置），避免把聊天框里的「重伤」误判。
    """
    if frame is None or getattr(frame, "size", 0) == 0:
        return False
    h, w = frame.shape[:2]
    crop = frame[int(h * 0.30) : int(h * 0.72), int(w * 0.30) : int(w * 0.72)]
    try:
        result, _ = _ocr()(crop)
    except Exception:  # noqa: BLE001 - OCR 不可用就当没死，别卡住主流程
        return False
    for _box, text, _score in result or []:
        joined = str(text)
        if any(word in joined for word in DOWN_WORDS):
            return True
    return False
