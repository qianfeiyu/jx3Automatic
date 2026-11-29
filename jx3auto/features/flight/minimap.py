"""读小地图玩家箭头的朝向角（凸性缺陷法）。

为什么不用「质心→最远点」：
  实测转动时读数会乱跳（差 177 度），因为最远点可能是轮廓的任何一个尖角。

为什么用凸性缺陷（convexity defect）：
  这个箭头是「带缺口的三角旗」——缺口是它最显著的不对称特征。
  取最深的凹陷点当「缺口位置」，朝向 = 缺口 → 质心 的方向，
  形状怎么转这个关系都不变，也不会有 180 度歧义。

颜色：实测箭头 H 25~30、S 120~164、V 150~255（亮金色），
      地图背景是灰白（S 很低），用这个范围能把它单独抠出来。
"""

from __future__ import annotations

import math

import cv2
import numpy as np

# 小地图整块范围 (x, y, w, h)：主人在截图上画红框，直接检测红框得到
DEFAULT_BOX = (2289, 61, 265, 244)
# 实测收紧：H 22~35、S≥110、V≥170。放宽会把雪地的浅黄也抓进来（实测掩码从 65 像素涨到 440）
HUE_RANGE = (22, 35)
SAT_MIN = 110
VAL_MIN = 170


class MinimapArrow:
    def __init__(self, box: tuple[int, int, int, int] = DEFAULT_BOX) -> None:
        # 箭头在小地图里不是固定像素位（实测 y 从 184 变到 151），
        # 所以每次都在这整块里找，而不是盯死一个点。
        self.box = box
        self._last_angle: float | None = None

    def mask(self, frame):
        """裁出小地图整块并提取黄色（箭头）掩码。"""
        x, y, w, h = self.box
        region = frame[max(0, y) : y + h, max(0, x) : x + w]
        if region.size == 0:
            return None, None
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(
            hsv,
            np.array([HUE_RANGE[0], SAT_MIN, VAL_MIN]),
            np.array([HUE_RANGE[1], 255, 255]),
        )
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        return region, mask

    def angle(self, frame) -> tuple[float, np.ndarray] | None:
        """返回 (朝向角, 掩码)。角度 0=正上，顺时针为正。"""
        region, mask = self.mask(frame)
        if mask is None:
            return None
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
        if not contours:
            return None
        # 只认「箭头那个尺寸」的块：面积 60~500、长宽比 0.4~2.5，
        # 否则地图上的小黄点、黄色图标会把结果带偏
        def arrow_like(contour):
            """箭头：面积适中、外框不大、填充率居中（实心楔形，不是细线也不是大块）。"""
            area = cv2.contourArea(contour)
            if not (60 <= area <= 500):
                return False
            _x, _y, w, h = cv2.boundingRect(contour)
            if not (10 <= w <= 40 and 10 <= h <= 40):
                return False
            ratio = w / float(h) if h else 0
            if not (0.45 <= ratio <= 2.2):
                return False
            fill = area / float(w * h)
            return 0.20 <= fill <= 0.95

        candidates = [c for c in contours if arrow_like(c)]
        if not candidates:
            return None
        contour = max(candidates, key=cv2.contourArea)

        moments = cv2.moments(contour)
        if moments["m00"] == 0:
            return None
        centroid = np.array([moments["m10"] / moments["m00"], moments["m01"] / moments["m00"]])

        hull_index = cv2.convexHull(contour, returnPoints=False)
        direction = None
        try:
            defects = cv2.convexityDefects(contour, hull_index)
        except cv2.error:
            defects = None
        if defects is not None and len(defects):
            # defects 形状是 (N, 1, 4)：[起点, 终点, 凹陷点, 深度]（深度是 8.8 定点数）
            flat = defects.reshape(-1, 4)
            deepest = flat[int(np.argmax(flat[:, 3]))]
            notch = contour[int(deepest[2])][0].astype(float)
            direction = centroid - notch
        if direction is None or np.hypot(*direction) < 1e-6:
            # 没有缺口（形状太糊）：退化成「质心→最远点」
            points = contour.reshape(-1, 2).astype(float)
            dist = ((points - centroid) ** 2).sum(axis=1)
            direction = points[int(np.argmax(dist))] - centroid

        dx, dy = float(direction[0]), float(direction[1])
        angle = math.degrees(math.atan2(dx, -dy))
        return angle, mask

    def angle_stable(self, frame, max_jump: float = 70.0) -> float | None:
        """带突变过滤的角度读取。

        实测偶尔会读出 150 度以上的跳变，而一次点击根本转不了那么多——
        那是识别偶发退化。跳变超过 max_jump 就当这帧失败，用上一帧的结果。
        """
        got = self.angle(frame)
        if got is None:
            return self._last_angle
        angle = got[0]
        if self._last_angle is not None:
            delta = (angle - self._last_angle + 180.0) % 360.0 - 180.0
            if abs(delta) > max_jump:
                return self._last_angle
        self._last_angle = angle
        return angle
