"""用主人刚给的箭头图（约 40x35）在小地图区域做「多尺度 + 旋转」匹配。

之前用 18x25 的模板在 (2180,83) 匹配到分数 0.7，但那个位置其实是别的黄色图标
（尺寸对不上、而且箭头本身不对称，不该出现 180 度自匹配）。
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

ARROW_SRC = Path(
    r"C:\Users\59655\.dsh\attachments\v1\objects\c0\c03beab9945a8c8cfba634f2557dffe6515c67aa1c7c5feed99970723b659164"
)
IMAGES = [
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\1d\1d660a2d6672a9d7b85f7c1100562e89fc0e4821d8bb957ea5bd2cddea2e34c3"),
    Path(r"C:\Users\59655\.dsh\attachments\v1\objects\47\479f871ee7d23ec22cbc7e593524dde7e5b50b627d8f7206edc3525ab5066dbb"),
]
REGION = (2100, 0, 2559, 360)


def arrow_patch() -> np.ndarray | None:
    image = cv2.imdecode(np.fromfile(str(ARROW_SRC), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        return None
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([15, 60, 150]), np.array([40, 255, 255]))
    ys, xs = np.nonzero(mask)
    if len(xs) < 50:
        return None
    x0, x1 = max(0, xs.min() - 2), min(image.shape[1], xs.max() + 3)
    y0, y1 = max(0, ys.min() - 2), min(image.shape[0], ys.max() + 3)
    patch = image[y0:y1, x0:x1]
    print(f"箭头模板 {patch.shape[1]}x{patch.shape[0]}（来自主人最新截图）")
    return patch


def match(region_gray, template_gray, scales, step=5):
    best = (-1.0, None, None, None)
    th, tw = template_gray.shape[:2]
    for scale in scales:
        scaled = cv2.resize(
            template_gray, (max(8, int(tw * scale)), max(8, int(th * scale))), interpolation=cv2.INTER_AREA
        )
        sh, sw = scaled.shape[:2]
        size = int(math.hypot(sh, sw)) + 6
        canvas = np.zeros((size, size), np.uint8)
        canvas[(size - sh) // 2 : (size - sh) // 2 + sh, (size - sw) // 2 : (size - sw) // 2 + sw] = scaled
        for angle in range(0, 360, step):
            matrix = cv2.getRotationMatrix2D((size / 2, size / 2), -angle, 1.0)
            rotated = cv2.warpAffine(canvas, matrix, (size, size))
            if rotated.shape[0] >= region_gray.shape[0] or rotated.shape[1] >= region_gray.shape[1]:
                continue
            result = cv2.matchTemplate(region_gray, rotated, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, loc = cv2.minMaxLoc(result)
            if mx > best[0]:
                best = (float(mx), angle, scale, loc)
    return best


def main() -> int:
    patch = arrow_patch()
    if patch is None:
        print("取不到箭头模板")
        return 1
    template = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    for path in IMAGES:
        image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            continue
        x0, y0, x1, y1 = REGION
        region = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        score, angle, scale, loc = match(region, template, (0.8, 0.9, 1.0, 1.1, 1.25, 1.4))
        if loc is None:
            print(f"{path.name[:10]}: 没匹配到")
            continue
        print(
            f"{path.name[:10]}: 分数 {score:.3f} 角度 {angle} 缩放 {scale} "
            f"位置 ({loc[0] + x0},{loc[1] + y0})"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
