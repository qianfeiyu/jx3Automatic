"""对候选位置做旋转匹配，比较两张图里的角度差异，找出会转的那个（玩家箭头）。"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

A = Path(r"C:\Users\59655\.dsh\attachments\v1\objects\1d\1d660a2d6672a9d7b85f7c1100562e89fc0e4821d8bb957ea5bd2cddea2e34c3")
B = Path(r"C:\Users\59655\.dsh\attachments\v1\objects\47\479f871ee7d23ec22cbc7e593524dde7e5b50b627d8f7206edc3525ab5066dbb")

CANDIDATES = [
    (2329, 82, 22, 25),
    (2184, 89, 26, 22),
    (2296, 127, 28, 17),
    (2411, 171, 15, 22),
    (2313, 254, 39, 11),
]


def load(path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def tight(image, box):
    x, y, w, h = box
    return cv2.cvtColor(image[y : y + h, x : x + w], cv2.COLOR_BGR2GRAY)


def padded(image, box, pad=22):
    x, y, w, h = box
    return cv2.cvtColor(
        image[max(0, y - pad) : y + h + pad, max(0, x - pad) : x + w + pad], cv2.COLOR_BGR2GRAY
    )


def best_angle(region, template, step=5):
    """把 template 旋转一圈到 region 里匹配，返回 (分数, 角度)。"""
    th, tw = template.shape[:2]
    size = int(math.hypot(th, tw)) + 4
    canvas = np.zeros((size, size), np.uint8)
    canvas[(size - th) // 2 : (size - th) // 2 + th, (size - tw) // 2 : (size - tw) // 2 + tw] = template
    best = (-1.0, None)
    for angle in range(0, 360, step):
        matrix = cv2.getRotationMatrix2D((size / 2, size / 2), -angle, 1.0)
        rotated = cv2.warpAffine(canvas, matrix, (size, size))
        if rotated.shape[0] >= region.shape[0] or rotated.shape[1] >= region.shape[1]:
            continue
        result = cv2.matchTemplate(region, rotated, cv2.TM_CCOEFF_NORMED)
        _mn, mx, _ml, _loc = cv2.minMaxLoc(result)
        if mx > best[0]:
            best = (float(mx), angle)
    return best


def main() -> int:
    a, b = load(A), load(B)
    print("位置\t\t\tA角度/A分数\tB角度/B分数\t角度差")
    for box in CANDIDATES:
        tpl_from_b = tight(b, box)
        tpl_from_a = tight(a, box)
        region_a = padded(a, box)
        region_b = padded(b, box)
        if 0 in tpl_from_a.shape or 0 in tpl_from_b.shape:
            continue
        score_a, angle_a = best_angle(region_a, tpl_from_b)
        score_b, angle_b = best_angle(region_b, tpl_from_a)
        delta = "-"
        if angle_a is not None and angle_b is not None:
            diff = (angle_a - angle_b) % 360
            if diff > 180:
                diff -= 360
            delta = f"{diff}"
        print(f"{box}\t{angle_a}/{score_a:.2f}\t\t{angle_b}/{score_b:.2f}\t\t{delta}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
