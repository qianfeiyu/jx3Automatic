"""实时验证：连续读小地图箭头角度，再转一个已知角度看角度变化量对不对。"""

from __future__ import annotations

import math
import os
import sys
import time
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ARROW_SRC = Path(
    r"C:\Users\59655\.dsh\attachments\v1\objects\84\844c3e8e8cbf7f99d7c8bffcae8b80839536fe2cba498fb3b6b6e18f077ea022"
)
# 箭头在小地图上的固定位置（两张不同朝向的截图都匹配到同一点）
ARROW_CENTER = (2180, 83)
PAD = 42


def arrow_template() -> np.ndarray:
    image = cv2.imdecode(np.fromfile(str(ARROW_SRC), dtype=np.uint8), cv2.IMREAD_COLOR)
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([15, 60, 150]), np.array([40, 255, 255]))
    ys, xs = np.nonzero(mask)
    patch = image[max(0, ys.min() - 1) : ys.max() + 2, max(0, xs.min() - 1) : xs.max() + 2]
    return cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)


def read_angle(frame, template):
    cx, cy = ARROW_CENTER
    region = frame[cy - PAD : cy + PAD, cx - PAD : cx + PAD]
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    th, tw = template.shape[:2]
    size = int(math.hypot(th, tw)) + 4
    canvas = np.zeros((size, size), np.uint8)
    canvas[(size - th) // 2 : (size - th) // 2 + th, (size - tw) // 2 : (size - tw) // 2 + tw] = template
    best = (-1.0, None)
    for angle in range(0, 360, 5):
        matrix = cv2.getRotationMatrix2D((size / 2, size / 2), -angle, 1.0)
        rotated = cv2.warpAffine(canvas, matrix, (size, size))
        result = cv2.matchTemplate(gray, rotated, cv2.TM_CCOEFF_NORMED)
        _mn, mx, _ml, _loc = cv2.minMaxLoc(result)
        if mx > best[0]:
            best = (float(mx), angle)
    return best


def main() -> int:
    template = arrow_template()
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.keyclient import KeyClient

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.4)
    keys = KeyClient()

    def read():
        return read_angle(grab_window(info), template)

    print("连续读 8 次（同一朝向，看稳定性）：")
    angles = []
    for _ in range(8):
        score, angle = read()
        angles.append((score, angle))
        time.sleep(0.15)
    for score, angle in angles:
        print(f"  分数 {score:.3f} 角度 {angle}")

    base_score, base_angle = max(angles, key=lambda item: item[0])
    print(f"\n基准角度 {base_angle}（分数 {base_score:.3f}）")

    print("转 45 度（按 [ 240ms），看角度变化：")
    keys.turn_key("[", 240)
    time.sleep(1.0)
    score2, angle2 = read()
    print(f"  转后 分数 {score2:.3f} 角度 {angle2}")
    if angle2 is not None and base_angle is not None:
        delta = (angle2 - base_angle) % 360
        if delta > 180:
            delta -= 360
        print(f"  角度变化 {delta:+d} 度（期望约 ±45，符号取决于转向键与角度的定义）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
