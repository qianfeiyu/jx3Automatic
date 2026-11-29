"""分析小地图截图：找玩家箭头并算出朝向角度。"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

IMAGES = [
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\b2\b200191f0f67f866f9c7bf9e94ed026af4fc92e488e28442624a09a960b41e2d"),
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\33\33fc8d86e8a8b1c0fbf04bffdf7ce95b94b77be59ebf57c224f1c42a247842d3"),
]


def blobs(image, min_area=20, max_area=3000):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    # 箭头是高亮的黄白色：饱和度适中、亮度很高
    mask = cv2.inRange(hsv, np.array([15, 40, 190]), np.array([40, 255, 255]))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < min_area or area > max_area:
            continue
        cx, cy = centroids[index]
        out.append({"area": area, "box": (x, y, w, h), "center": (float(cx), float(cy))})
    out.sort(key=lambda item: -item["area"])
    return out


def tip_angle(image, mask_box):
    """在给定框内找箭尖：离质心最远的点，返回角度（0=上，顺时针为正）。"""
    x, y, w, h = mask_box
    patch = image[max(0, y - 2) : y + h + 2, max(0, x - 2) : x + w + 2]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([15, 40, 190]), np.array([40, 255, 255]))
    ys, xs = np.nonzero(mask)
    if len(xs) < 10:
        return None
    cx, cy = xs.mean(), ys.mean()
    dist = (xs - cx) ** 2 + (ys - cy) ** 2
    tip_index = int(np.argmax(dist))
    dx = xs[tip_index] - cx
    dy = ys[tip_index] - cy
    # 图像坐标 y 向下：angle = atan2(dx, -dy) 让「正上方」为 0，顺时针为正
    import math

    return math.degrees(math.atan2(dx, -dy)), (float(cx), float(cy)), int(dist[tip_index] ** 0.5)


def main() -> int:
    for path in IMAGES:
        if not path.exists():
            print("找不到:", path)
            continue
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            print("读不了:", path)
            continue
        print(f"\n=== {path.name[:12]} 尺寸 {image.shape[1]}x{image.shape[0]} ===")
        items = blobs(image)
        print(f"高亮色块 {len(items)} 个：")
        for item in items[:8]:
            print(f"  面积 {item['area']:>5} 框 {item['box']} 中心 ({item['center'][0]:.0f},{item['center'][1]:.0f})")
        if items:
            for item in items[:3]:
                result = tip_angle(image, item["box"])
                if result:
                    angle, center, radius = result
                    print(
                        f"  → 候选 框{item['box']} 中心({center[0]:.0f},{center[1]:.0f})"
                        f" 箭尖距 {radius}px 角度 {angle:+.1f} 度"
                    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
