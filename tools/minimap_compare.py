"""对比两张不同朝向的全屏截图，找出小地图上「位置不变、形状变了」的玩家箭头。"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

A = Path(r"C:\Users\59655\.dsh\attachments\v1\objects\1d\1d660a2d6672a9d7b85f7c1100562e89fc0e4821d8bb957ea5bd2cddea2e34c3")
B = Path(r"C:\Users\59655\.dsh\attachments\v1\objects\47\479f871ee7d23ec22cbc7e593524dde7e5b50b627d8f7206edc3525ab5066dbb")

REGION = (2150, 10, 2559, 330)  # 右上角小地图范围 (x0,y0,x1,y1)


def load(path):
    return cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)


def yellow_mask(image):
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, np.array([15, 60, 150]), np.array([40, 255, 255]))


def blobs(image, region):
    x0, y0, x1, y1 = region
    crop = image[y0:y1, x0:x1]
    mask = yellow_mask(crop)
    count, _labels, stats, cents = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for index in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[index])
        if area < 80 or area > 900:
            continue
        out.append(
            {
                "area": area,
                "box": (x + x0, y + y0, w, h),
                "center": (float(cents[index][0]) + x0, float(cents[index][1]) + y0),
            }
        )
    return out


def main() -> int:
    a, b = load(A), load(B)
    if a is None or b is None:
        print("读图失败")
        return 1
    print(f"A {a.shape[1]}x{a.shape[0]}  B {b.shape[1]}x{b.shape[0]}")
    ba, bb = blobs(a, REGION), blobs(b, REGION)
    print(f"A 候选 {len(ba)}  B 候选 {len(bb)}")

    pairs = []
    for item_a in ba:
        for item_b in bb:
            dx = abs(item_a["center"][0] - item_b["center"][0])
            dy = abs(item_a["center"][1] - item_b["center"][1])
            if dx <= 6 and dy <= 6:
                pairs.append((item_a, item_b, math.hypot(dx, dy)))
    print(f"两张图里位置几乎相同的候选 {len(pairs)} 对：")

    for item_a, item_b, dist in pairs:
        x, y, w, h = item_a["box"]
        pad = 6
        ca = a[max(0, y - pad) : y + h + pad, max(0, x - pad) : x + w + pad]
        cb = b[max(0, y - pad) : y + h + pad, max(0, x - pad) : x + w + pad]
        if ca.shape != cb.shape or ca.size == 0:
            continue
        # 同一位置的灰度差异：形状变了的会差异大
        ga = cv2.cvtColor(ca, cv2.COLOR_BGR2GRAY).astype(np.int16)
        gb = cv2.cvtColor(cb, cv2.COLOR_BGR2GRAY).astype(np.int16)
        diff = float(np.mean(np.abs(ga - gb)))
        print(
            f"  位置({x},{y},{w},{h}) 面积A={item_a['area']} 面积B={item_b['area']}"
            f" 位置差 {dist:.1f}px 灰度差 {diff:.1f}"
            + ("   ← 形状变了，可能是箭头" if diff > 40 else "")
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
