"""细看小地图截图里的候选：形状、填充率、颜色，用来认出玩家箭头。"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

IMAGES = [
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\b2\b200191f0f67f866f9c7bf9e94ed026af4fc92e488e28442624a09a960b41e2d"),
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\33\33fc8d86e8a8b1c0fbf04bffdf7ce95b94b77be59ebf57c224f1c42a247842d3"),
]


def candidates(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([12, 30, 170]), np.array([45, 255, 255]))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
    rows = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < 60 or area > 1200:
            continue
        fill = area / float(w * h)
        comp = (labels[y : y + h, x : x + w] == index).astype(np.uint8)
        moments = cv2.moments(comp, binaryImage=True)
        # 三角形的填充率在 0.45~0.65；方形/圆形 0.75+
        rows.append(
            {
                "area": area,
                "box": (x, y, w, h),
                "center": (float(centroids[index][0]), float(centroids[index][1])),
                "fill": fill,
                "aspect": w / float(h),
                "m00": moments["m00"],
            }
        )
    rows.sort(key=lambda r: -r["area"])
    return rows


def arrow_angle(image, box):
    x, y, w, h = box
    patch = image[max(0, y - 1) : y + h + 1, max(0, x - 1) : x + w + 1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([12, 30, 170]), np.array([45, 255, 255]))
    ys, xs = np.nonzero(mask)
    if len(xs) < 10:
        return None
    cx, cy = xs.mean(), ys.mean()
    best = int(np.argmax((xs - cx) ** 2 + (ys - cy) ** 2))
    dx, dy = xs[best] - cx, ys[best] - cy
    radius = math.hypot(dx, dy)
    return math.degrees(math.atan2(dx, -dy)), radius


def main() -> int:
    for path in IMAGES:
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            continue
        h, w = image.shape[:2]
        print(f"\n=== {path.name[:10]} {w}x{h} ===")
        for row in candidates(image)[:12]:
            angle = arrow_angle(image, row["box"])
            mark = ""
            if row["fill"] < 0.7 and 0.6 < row["aspect"] < 1.7:
                mark = "  ← 像三角形"
            angle_text = "" if angle is None else f" 角度 {angle[0]:+.0f} 半径 {angle[1]:.0f}px"
            print(
                f"  面积 {row['area']:>4} 框 {row['box']} 中心({row['center'][0]:.0f},{row['center'][1]:.0f})"
                f" 填充 {row['fill']:.2f} 长宽比 {row['aspect']:.2f}{angle_text}{mark}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
