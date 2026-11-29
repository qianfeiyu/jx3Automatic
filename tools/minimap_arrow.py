"""在实机画面里找小地图上的玩家箭头，并用旋转模板匹配算朝向。

原理：箭头形状固定、只是绕中心旋转。把箭头模板按 5 度一档转 72 次去匹配，
最高分那档的角度就是当前朝向（0=正上，顺时针为正）。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ARROW_SOURCE = Path(
    r"C:\Users\59655\.dsh\attachments\v1\objects\84\844c3e8e8cbf7f99d7c8bffcae8b80839536fe2cba498fb3b6b6e18f077ea022"
)
TEMPLATE_OUT = ROOT / "templates" / "flight" / "minimap_arrow.png"


def yellow_mask(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, np.array([15, 60, 150]), np.array([40, 255, 255]))


def crop_arrow_template() -> np.ndarray | None:
    """从主人给的箭头截图里裁出箭头本体（去掉周围背景）。"""
    image = cv2.imdecode(np.fromfile(str(ARROW_SOURCE), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    mask = yellow_mask(image)
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        return None
    x0, x1 = xs.min(), xs.max() + 1
    y0, y1 = ys.min(), ys.max() + 1
    patch = image[y0:y1, x0:x1]
    TEMPLATE_OUT.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(TEMPLATE_OUT), patch)
    print(f"箭头模板 {patch.shape[1]}x{patch.shape[0]} → {TEMPLATE_OUT}")
    return patch


def rotated_match(region_gray, template_gray, step: int = 5):
    """把模板旋转一圈去匹配，返回 (最佳角度, 分数, 位置)。"""
    th, tw = template_gray.shape[:2]
    size = int(math.hypot(th, tw)) + 4
    canvas = np.zeros((size, size), dtype=np.uint8)
    oy = (size - th) // 2
    ox = (size - tw) // 2
    canvas[oy : oy + th, ox : ox + tw] = template_gray

    best = (None, -1.0, None)
    for angle in range(0, 360, step):
        matrix = cv2.getRotationMatrix2D((size / 2, size / 2), -angle, 1.0)
        rotated = cv2.warpAffine(canvas, matrix, (size, size), flags=cv2.INTER_LINEAR)
        if rotated.shape[0] >= region_gray.shape[0] or rotated.shape[1] >= region_gray.shape[1]:
            continue
        result = cv2.matchTemplate(region_gray, rotated, cv2.TM_CCOEFF_NORMED)
        _min, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
        if max_val > best[1]:
            best = (angle, float(max_val), max_loc)
    return best


def main() -> int:
    template = crop_arrow_template()
    if template is None:
        print("裁不出箭头模板")
        return 1
    template_gray = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)

    import os

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    frame = grab_window(info)
    cv2.imwrite(str(ROOT / "debug" / "minimap_frame.png"), frame)

    mask = yellow_mask(frame)
    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
    candidates = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < 120 or area > 800:
            continue
        if not (0.5 <= w / float(h) <= 2.0):
            continue
        candidates.append((area, (x, y, w, h), (float(centroids[index][0]), float(centroids[index][1]))))
    candidates.sort(key=lambda item: -item[0])
    print(f"黄色候选 {len(candidates)} 个（面积最大的前 5）：")

    best_overall = None
    for area, (x, y, w, h), center in candidates[:5]:
        pad = 12
        region = frame[max(0, y - pad) : y + h + pad, max(0, x - pad) : x + w + pad]
        region_gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        angle, score, loc = rotated_match(region_gray, template_gray)
        print(
            f"  面积 {area:>4} 框 ({x},{y},{w},{h}) 中心 ({center[0]:.0f},{center[1]:.0f})"
            f" → 最佳角度 {angle} 分数 {score:.3f}"
        )
        if best_overall is None or score > best_overall[0]:
            best_overall = (score, angle, (x, y, w, h), center)

    if best_overall:
        score, angle, box, center = best_overall
        print(
            f"\n最可能是玩家箭头：框 {box} 中心 ({center[0]:.0f},{center[1]:.0f})"
            f" 分数 {score:.3f} 朝向角 {angle} 度"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
