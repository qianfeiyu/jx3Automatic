"""靠「尺」字定位路引距离文字，从而得到目标在屏幕上的横向位置。

为什么不用图标模板：
  路引图标（绿色菱形）和环境里的绿草、UI 绿条区分不开——实测模板匹配出来的
  全是 15×18 的 UI 图标（分数 0.8+），真图标反而找不到。

为什么用「尺」字：
  距离文字「251尺」里的「尺」形状固定、对比度高；实测匹配分数 1.000，
  第二候选只有 0.505，非常干净。数字会变、字不会变。
"""

from __future__ import annotations

import re
from pathlib import Path

import cv2
import numpy as np

from jx3auto.features.flight.quest import parse_distance

DEFAULT_TEMPLATE = Path("templates/flight/quest/chi.png")
# 文字左边留多少像素去抠「251」（数字最多四位数）
LEFT_MARGIN = 78


class DistanceTextMarker:
    """在画面上找「N尺」文字，返回 (距离, 文字框)。"""

    def __init__(self, template_path: Path | str = DEFAULT_TEMPLATE, threshold: float = 0.6) -> None:
        self.template_path = Path(template_path)
        self.threshold = float(threshold)
        self._template = None
        self._templates = None
        self._ocr = None

    def _load_all(self) -> list[np.ndarray]:
        """加载所有 chi*.png —— 同一行字在不同场景/缩放下渲染会略有差别，
        多存几个模板比调阈值靠谱（实测某个模板在新画面上只有 0.57 分）。"""
        if self._templates is None:
            paths = [self.template_path]
            folder = self.template_path.parent
            if folder.is_dir():
                paths += sorted(p for p in folder.glob("chi*.png") if p != self.template_path)
            loaded = []
            for path in paths:
                image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
                if image is None:
                    continue
                gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
                loaded.append(cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)[1])
            self._templates = loaded
        return self._templates

    def _load(self) -> np.ndarray | None:
        if self._template is None:
            image = cv2.imdecode(
                np.fromfile(str(self.template_path), dtype=np.uint8), cv2.IMREAD_COLOR
            )
            if image is None:
                return None
            # 二值化：字背后的背景每帧都在变（草地/天空/UI），直接灰度匹配会掉到 0.65，
            # 二值化后只看字形，位置仍然准
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            _thr, self._template = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)
        return self._template

    def _engine(self):
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
        return self._ocr

    def candidates(self, frame, limit: int = 5) -> list[tuple[float, tuple[int, int, int, int]]]:
        templates = self._load_all()
        if not templates or frame is None or frame.size == 0:
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        _thr, binary = cv2.threshold(gray, 150, 255, cv2.THRESH_BINARY)
        found: list[tuple[float, tuple[int, int, int, int]]] = []
        for template in templates:
            result = cv2.matchTemplate(binary, template, cv2.TM_CCOEFF_NORMED)
            th, tw = template.shape[:2]
            for _ in range(limit):
                _min, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
                if max_val < self.threshold:
                    break
                found.append((float(max_val), (int(max_loc[0]), int(max_loc[1]), tw, th)))
                x0 = max(0, max_loc[0] - tw // 2)
                y0 = max(0, max_loc[1] - th // 2)
                result[y0 : y0 + th, x0 : x0 + tw] = -1.0
        found.sort(key=lambda item: -item[0])
        return found

    def anchor(self, frame) -> tuple[int, int, float] | None:
        """只做模板匹配，返回「尺」字中心 (cx, cy, 分数)。

        转向只需要横向位置，不必跑 OCR——实测 OCR 检测要 2.5 秒，而纯匹配 67 毫秒。
        「N尺」里数字位数变化会让文字整体宽度变一点，但「尺」字位置的偏差
        相对屏幕宽度只有 1% 左右，转向完全够用。
        """
        found = self.candidates(frame, limit=1)
        if not found:
            return None
        score, (x, y, w, h) = found[0]
        return x + w // 2, y + h // 2, score

    def locate(self, frame) -> tuple[float, tuple[int, int, int, int]] | None:
        """返回 (距离尺, 整个「N尺」文字的框)；找不到返回 None。"""
        for _score, (x, y, w, h) in self.candidates(frame):
            left = max(0, x - LEFT_MARGIN)
            top = max(0, y - 8)
            crop = frame[top : y + h + 8, left : x + w + 4]
            if crop.size == 0:
                continue
            big = cv2.resize(crop, None, fx=4.0, fy=4.0, interpolation=cv2.INTER_CUBIC)
            # 用检测拿精确文字框（只跑这一小块，很便宜）
            result, _ = self._engine()(big)
            for row in result or []:
                text = str(row[1])
                # 右边那个「尺」常被认成 R/Q/厂，但我们靠模板已经确认它就在那儿，
                # 所以左边读出来的数字就是距离，不必等它认对字。
                distance = parse_distance(text)
                if distance is None:
                    digits = re.findall(r"\d+", text)
                    if len(digits) == 1:
                        distance = float(digits[0])
                if distance is None:
                    continue
                xs = [p[0] / 4.0 for p in row[0]]
                ys = [p[1] / 4.0 for p in row[0]]
                box = (
                    int(min(xs)) + left,
                    int(min(ys)) + top,
                    int(max(xs) - min(xs)),
                    int(max(ys) - min(ys)),
                )
                return distance, box
        return None
