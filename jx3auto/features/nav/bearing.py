"""读取底部「距离+方向」指示器：绿色箭头指向目标方位（相对角色朝向）。"""

from __future__ import annotations

import math

import cv2
import numpy as np


def find_bearing_arrow(frame: np.ndarray):
    """返回 (angle_deg, cx, cy, area) 或 None。

    angle_deg：0 = 正上方（角色正对目标），正值 = 目标在右侧（顺时针）。
    """
    h, w = frame.shape[:2]
    roi_y0, roi_y1 = int(h * 0.72), int(h * 0.95)
    roi_x0, roi_x1 = int(w * 0.30), int(w * 0.70)
    roi = frame[roi_y0:roi_y1, roi_x0:roi_x1]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (78, 90, 90), (105, 255, 255))
    if mask.sum() == 0:
        return None
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    best = None
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area >= 400 and bw >= 25 and bh >= 25:
            if best is None or area > stats[best][4]:
                best = i
    if best is None:
        return None
    x, y, bw, bh, area = stats[best]
    ys, xs = np.where(labels == best)
    cx, cy = float(xs.mean()), float(ys.mean())
    d = (xs - cx) ** 2 + (ys - cy) ** 2
    tip = int(np.argmax(d))
    tx, ty = float(xs[tip]), float(ys[tip])
    ang = math.degrees(math.atan2(tx - cx, -(ty - cy)))
    return ang, cx + roi_x0, cy + roi_y0, float(area)
