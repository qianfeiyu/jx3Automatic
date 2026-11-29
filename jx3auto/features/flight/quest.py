"""路引/任务距离：读游戏自己显示的「距离目标 XXX 尺」。

为什么用它而不用两个坐标相减（2026-11-11 与主人的讨论）：
  - 坐标 OCR 的 z 有 ~2% 脏值，水平距离也要两次读数相减，误差叠加；
  - 而游戏直接把「距离目标多少尺」写在界面上——这是它内部算好的数，读一次就够；
  - 有了这个数，「要不要爬高」才有依据：距离远 → 需要更多高度去滑。

格式先按常见写法兼容几种：
  「距离目标 356 尺」「目标距离：356尺」「356 尺」「356尺」
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import cv2

_NUM = r"(\d[\d,]*(?:\.\d+)?)"
DISTANCE_PATTERNS = [
    re.compile(r"距离[^0-9]{0,6}" + _NUM),
    re.compile(r"目标[^0-9]{0,6}" + _NUM),
    re.compile(_NUM + r"\s*尺"),
]


def parse_distance(text: str) -> float | None:
    """从 OCR 文本里抠出「多少尺」；抠不到返回 None。"""
    if not text:
        return None
    for pattern in DISTANCE_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        raw = match.group(1).replace(",", "")
        try:
            value = float(raw)
        except ValueError:
            continue
        if 0 <= value <= 100_000:
            return round(value, 1)
    return None


def height_needed(distance: float, glide_ratio: float, *, margin: float = 1.15) -> float:
    """走完这段距离大概需要多少高度（米）。

    glide_ratio = 水平距离 / 高度下降，来自示教的下降段统计；
    margin 是安全余量，避免刚好滑到半路掉下来。
    """
    if glide_ratio <= 0:
        raise ValueError("glide_ratio must be positive")
    return distance / glide_ratio * margin


class DistanceReader:
    """按固定区域 OCR 读距离（固定位置的任务追踪面板用）。"""

    def __init__(self, region: tuple[int, int, int, int] | None = None, *, scale: float = 2.0) -> None:
        self.region = tuple(region) if region else None
        self.scale = scale
        self._ocr = None

    def read_text(self, frame) -> str:
        import cv2

        if frame is None or self.region is None:
            return ""
        x, y, w, h = self.region
        crop = frame[max(0, y) : max(0, y) + h, max(0, x) : max(0, x) + w]
        if crop.size == 0:
            return ""
        if self.scale != 1.0:
            crop = cv2.resize(crop, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_CUBIC)
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
        result, _ = self._ocr(crop, use_det=False, use_cls=False, use_rec=True)
        if not result:
            return ""
        return " ".join(str(row[0] if len(row) == 2 else row[1]) for row in result)

    def read(self, frame) -> float | None:
        return parse_distance(self.read_text(frame))


class MarkerDistanceReader:
    """路引（世界空间里的绿色菱形）下方的距离文字。

    图标会跟着镜头移动，所以不能固定坐标：先模板找到图标，再读它正下方的文字。
    实测（2026-11-11）：图标 56×58 像素，「46尺」在图标下方约 23 像素处、约 27×15 像素，
    放大 4 倍后 OCR 置信度 0.96。
    """

    def __init__(
        self,
        template_path,
        *,
        threshold: float = 0.45,
        scale: float = 4.0,
        scales: tuple[float, ...] = (0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1),
        dx: int = -5,
        dy: int = 20,
        width: int = 80,
        height: int = 52,
    ) -> None:
        self.template_path = template_path
        self.threshold = threshold
        self.scale = scale
        self.scales = scales
        self.dx, self.dy, self.width, self.height = dx, dy, width, height
        self._template = None
        self._templates = None
        self._ocr = None
        self._last_box = None
        self._last_seen = 0.0

    def _load(self):
        if self._template is None:
            import numpy as np

            template = cv2.imdecode(np.fromfile(str(self.template_path), dtype=np.uint8), cv2.IMREAD_COLOR)
            # 匹配用灰度 + 半分辨率：整屏 2553x1350 上做彩色匹配要 400ms，太慢
            self._template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        return self._template

    def _load_all(self):
        """把所有模板都读进来。

        同一个路引在不同距离/场景下**形状比例都不一样**（实测大的 56×58、小的 28×37），
        一套模板一个尺度集合根本覆盖不了，所以同目录下的 marker_*.png 全部一起用。
        """
        if self._templates is not None:
            return self._templates
        import numpy as np

        paths = [Path(self.template_path)]
        folder = paths[0].parent
        if folder.is_dir():
            paths += sorted(p for p in folder.glob("marker_*.png") if p != paths[0])
        templates = []
        for path in paths:
            image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is not None:
                templates.append(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY))
        self._templates = templates
        return templates

    def find_all(self, frame, limit: int = 8) -> list[tuple[int, int, int, int]]:
        """返回所有像路引的候选框（按分数排序）。

        只取最高分不够：界面上有别的东西长得像菱形（实测右上角有个矩形icon），
        匹配到假的就整个返回 None，真正的路引反而没机会。
        """
        templates = self._load_all()
        if not templates or frame is None or frame.size == 0:
            return []
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)

        found: list[tuple[float, int, int, int, int]] = []
        for template in templates:
            th, tw = template.shape[:2]
            for scale in self.scales:
                tw_s = max(8, int(tw * scale * 0.5))
                th_s = max(8, int(th * scale * 0.5))
                if tw_s >= small.shape[1] or th_s >= small.shape[0]:
                    continue
                tpl = cv2.resize(template, (tw_s, th_s), interpolation=cv2.INTER_AREA)
                result = cv2.matchTemplate(small, tpl, cv2.TM_CCOEFF_NORMED)
                for _ in range(limit):
                    _min, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
                    if max_val < self.threshold:
                        break
                    found.append((max_val, max_loc[0] * 2, max_loc[1] * 2, int(tw * scale), int(th * scale)))
                    # 抑制这一块，避免同一个位置被反复取
                    x0 = max(0, max_loc[0] - tw_s // 2)
                    y0 = max(0, max_loc[1] - th_s // 2)
                    result[y0 : y0 + th_s, x0 : x0 + tw_s] = -1.0

        found.sort(key=lambda f: -f[0])
        boxes = [(x, y, w, h) for _score, x, y, w, h in found[:limit]]
        if boxes:
            self._last_box = boxes[0]
            self._last_seen = time.time()
        return boxes

    def find(self, frame) -> tuple[int, int, int, int] | None:
        """返回最像的一个候选框（兼容旧接口）。"""
        boxes = self.find_all(frame, limit=1)
        if boxes:
            return boxes[0]
        # 跟踪：在上次位置附近用更低的阈值再找
        if self._last_box is not None and time.time() - self._last_seen <= 3.0:
            template = self._load()
            if template is None:
                return None
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
            x, y, w, h = self._last_box
            pad = 140
            left = max(0, int((x - pad) * 0.5))
            top = max(0, int((y - pad) * 0.5))
            right = min(small.shape[1], int((x + w + pad) * 0.5))
            bottom = min(small.shape[0], int((y + h + pad) * 0.5))
            area = small[top:bottom, left:right]
            if area.size:
                best = (0.0, 0, 0, w, h)
                th, tw = template.shape[:2]
                for scale in (1.3, 1.5, 1.7, 0.5, 0.6):
                    tw_s = max(8, int(tw * scale * 0.5))
                    th_s = max(8, int(th * scale * 0.5))
                    if tw_s >= area.shape[1] or th_s >= area.shape[0]:
                        continue
                    tpl = cv2.resize(template, (tw_s, th_s), interpolation=cv2.INTER_AREA)
                    result = cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED)
                    _min, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
                    if max_val > best[0]:
                        best = (max_val, max_loc[0] * 2 + left * 2, max_loc[1] * 2 + top * 2, int(tw * scale), int(th * scale))
                if best[0] >= max(0.4, self.threshold - 0.2):
                    self._last_box = best[1:]
                    self._last_seen = time.time()
                    return self._last_box
        return None

    def read(self, frame) -> tuple[float | None, tuple[int, int, int, int] | None]:
        """在所有候选框里挑「下方能读出距离」的那个。"""
        boxes = self.find_all(frame)
        if not boxes and self._last_box is not None and time.time() - self._last_seen <= 3.0:
            tracked = self.find(frame)  # 走跟踪分支
            boxes = [tracked] if tracked else []
        if not boxes:
            return None, None
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()

        for box in boxes:
            x, y, w, h = box
            left = max(0, x + self.dx)
            top = max(0, y + h + self.dy)
            crop = frame[top : top + self.height, left : left + self.width]
            if crop.size == 0:
                continue
            if self.scale != 1.0:
                crop = cv2.resize(crop, None, fx=self.scale, fy=self.scale, interpolation=cv2.INTER_CUBIC)
            result, _ = self._ocr(crop, use_det=False, use_cls=False, use_rec=True)
            if not result:
                continue
            text = " ".join(str(row[0] if len(row) == 2 else row[1]) for row in result)
            distance = parse_distance(text)
            if distance is not None:
                self._last_box = box
                self._last_seen = time.time()
                return distance, box
        return None, boxes[0]


def main(argv: list[str] | None = None) -> int:
    import argparse
    import time

    parser = argparse.ArgumentParser(description="读路引距离")
    parser.add_argument("--frame", default=None, help="用一张截图测试")
    parser.add_argument("--live", action="store_true", help="实时抓游戏窗口")
    parser.add_argument("--template", default="templates/flight/quest/marker.png")
    parser.add_argument("--seconds", type=float, default=10.0)
    args = parser.parse_args(argv)

    reader = MarkerDistanceReader(args.template)

    if args.frame:
        image = cv2.imread(args.frame)
        start = time.time()
        distance, box = reader.read(image)
        print({"distance": distance, "box": box, "ms": round((time.time() - start) * 1000)})
        return 0 if distance is not None else 2

    if args.live:
        import os

        from jx3auto.core.capture import grab_window
        from jx3auto.core.window import find_window

        os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
        info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
        deadline = time.time() + args.seconds
        last = None
        while time.time() < deadline:
            distance, _box = reader.read(grab_window(info))
            if distance != last:
                print("距离目标:", distance if distance is not None else "没找到路引")
                last = distance
            time.sleep(0.2)
        return 0 if last is not None else 2

    print("用 --frame <截图> 或 --live")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())



