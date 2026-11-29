"""用主人确认过的箭头图，在小地图上做旋转匹配，读朝向角。

角度约定：0 = 正上（北），顺时针为正。
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ARROW_SRC = Path(
    r"C:\Users\59655\.dsh\attachments\v1\objects\84\844c3e8e8cbf7f99d7c8bffcae8b80839536fe2cba498fb3b6b6e18f077ea022"
)
IMAGES = [
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\1d\1d660a2d6672a9d7b85f7c1100562e89fc0e4821d8bb957ea5bd2cddea2e34c3"),
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\47\479f871ee7d23ec22cbc7e593524dde7e5b50b627d8f7206edc3525ab5066dbb"),
]
REGION = (2150, 10, 2559, 340)


def arrow_template() -> np.ndarray | None:
    image = cv2.imdecode(np.fromfile(str(ARROW_SRC), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([15, 60, 150]), np.array([40, 255, 255]))
    ys, xs = np.nonzero(mask)
    if len(xs) < 30:
        return None
    x0, x1 = max(0, xs.min() - 1), xs.max() + 2
    y0, y1 = max(0, ys.min() - 1), ys.max() + 2
    patch = image[y0:y1, x0:x1]
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    print(f"箭头模板 {gray.shape[1]}x{gray.shape[0]}")
    return gray


def match(region_gray, template_gray, step=5):
    th, tw = template_gray.shape[:2]
    size = int(math.hypot(th, tw)) + 4
    canvas = np.zeros((size, size), np.uint8)
    canvas[(size - th) // 2 : (size - th) // 2 + th, (size - tw) // 2 : (size - tw) // 2 + tw] = template_gray
    best = (-1.0, None, None)
    for angle in range(0, 360, step):
        matrix = cv2.getRotationMatrix2D((size / 2, size / 2), -angle, 1.0)
        rotated = cv2.warpAffine(canvas, matrix, (size, size))
        result = cv2.matchTemplate(region_gray, rotated, cv2.TM_CCOEFF_NORMED)
        _mn, mx, _ml, loc = cv2.minMaxLoc(result)
        if mx > best[0]:
            best = (float(mx), angle, loc)
    return best


def main() -> int:
    template = arrow_template()
    if template is None:
        print("取不到箭头模板")
        return 1
    for path in IMAGES:
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            continue
        x0, y0, x1, y1 = REGION
        region = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        score, angle, loc = match(region, template)
        if loc is not None:
            print(
                f"{path.name[:10]}: 分数 {score:.3f} 角度 {angle} 度 "
                f"位置 ({loc[0] + x0},{loc[1] + y0})"
            )
        else:
            print(f"{path.name[:10]}: 没匹配到")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
