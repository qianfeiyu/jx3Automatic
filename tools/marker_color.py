"""按颜色找路引（绿色菱形），比模板匹配稳。

模板匹配实测全是误匹配：屏幕上一堆 15×18 的小图标分数都有 0.8+，
而真路引（约 28×37）反而没被选中。但路引的颜色非常鲜艳（绿色），
用 HSV 直接筛更可靠。

    python tools/marker_color.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 路引绿：色相在 35~95（OpenCV 的 H 是 0~180），饱和度和亮度都要够高
HUE_LOW, HUE_HIGH = 35, 95
MIN_SAT, MIN_VAL = 110, 130
MIN_AREA, MAX_AREA = 250, 2600
MIN_SIDE, MAX_SIDE = 18, 52
ASPECT_LOW, ASPECT_HIGH = 0.55, 1.15


def find_green_blobs(frame) -> list[tuple[int, int, int, int, int]]:
    """返回 [(面积, x, y, w, h)]，按面积从大到小。"""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(
        hsv,
        np.array([HUE_LOW, MIN_SAT, MIN_VAL]),
        np.array([HUE_HIGH, 255, 255]),
    )
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask, 8)
    blobs = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < MIN_AREA or area > MAX_AREA:
            continue
        if not (MIN_SIDE <= w <= MAX_SIDE and MIN_SIDE <= h <= MAX_SIDE):
            continue
        aspect = min(w, h) / max(w, h)
        if not (ASPECT_LOW <= aspect <= ASPECT_HIGH):
            continue
        blobs.append((area, x, y, w, h))
    blobs.sort(key=lambda item: -item[0])
    return blobs


def main() -> int:
    import os

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    frame = grab_window(info)
    blobs = find_green_blobs(frame)
    print(f"绿色色块 {len(blobs)} 个（面积 / 框）：")
    ocr = None
    for area, x, y, w, h in blobs[:10]:
        # 图标正下方那块：水平居中、往下偏一点
        left = max(0, x + w // 2 - 45)
        top = max(0, y + h)
        patch = frame[top : top + 42, left : left + 90]
        text = ""
        number = None
        if patch.size:
            if ocr is None:
                from rapidocr_onnxruntime import RapidOCR

                ocr = RapidOCR()
            big = cv2.resize(patch, None, fx=4.0, fy=4.0, interpolation=cv2.INTER_CUBIC)
            result, _ = ocr(big, use_det=False, use_cls=False, use_rec=True)
            if result:
                text = " ".join(str(row[0] if len(row) == 2 else row[1]) for row in result)
                from jx3auto.features.flight.quest import parse_distance

                number = parse_distance(text)
        mark = "  ← 可能是真路引" if number is not None else ""
        print(
            f"  面积 {area:>5}  框 ({x},{y},{w},{h})  中心 x={x + w // 2}"
            f"  下方文字={text!r}  距离={number}{mark}"
        )
    cv2.imwrite(str(ROOT / "debug" / "marker_green.png"), frame)
    mask = cv2.inRange(
        cv2.cvtColor(frame, cv2.COLOR_BGR2HSV),
        np.array([HUE_LOW, MIN_SAT, MIN_VAL]),
        np.array([HUE_HIGH, 255, 255]),
    )
    cv2.imwrite(str(ROOT / "debug" / "marker_green_mask.png"), mask)
    print("已保存 debug/marker_green.png 与 mask")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
