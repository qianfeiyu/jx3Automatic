"""从小地图箭头掩码求朝向（端宽法）。

关键发现（2026-11-19，把掩码打印成字符画看出来的）：
  这个箭头是「楔形」——**窄的一头是箭尖，宽的一头是尾（还带个凹口）**。
  所以「离质心最远的点」会选到宽尾的两个角，直接差 180 度（之前角度乱跳就是这个原因）。

正确做法：
  ① 用主成分分析求箭头的长轴方向
  ② 把像素投影到长轴上，取两端各 20% 的像素
  ③ 分别算两端沿垂直方向的「宽度」——窄的那端是箭尖
  ④ 朝向 = 从宽端中心指向窄端中心
"""

from __future__ import annotations

import math

import cv2
import numpy as np

# 2026-11-19 主人把界面缩放调回原比例后重新标定：小地图整体上移约 40 像素
DEFAULT_BOX = (2270, 25, 290, 270)
HUE_RANGE = (22, 35)
SAT_MIN = 110
VAL_MIN = 170

# 2026-11-22 实测：小地图始终以玩家为中心，所以玩家箭头在框内的位置几乎不变
# （bbox 左上角稳定落在 (146~149, 110~111)，尺寸 9~21 像素）。据此收窄搜索范围，
# 免得把地图上别的黄色图标、任务标记当成箭头——那是之前「转向对不准」的主因之一。
ARROW_ROI = (134, 98, 48, 48)
# 正常箭头面积 84~114；实测异常帧都在 159~242——那是箭头和地图线条粘成一块了
AREA_RANGE = (50, 150)
# 正常箭头扁平度 2.9~11.7，粘黏帧会掉到 1.1~1.4
MIN_ELONGATION = 2.2


def _largest_blob(image) -> np.ndarray | None:
    """在给定的小图里找最像箭头的连通块，返回它的掩码 patch。"""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(
        hsv, np.array([HUE_RANGE[0], SAT_MIN, VAL_MIN]), np.array([HUE_RANGE[1], 255, 255])
    )
    # 关键：原版掩码优先，闭运算版只当兜底。
    # 闭运算会把箭头和旁边的小地图线条粘成一块（面积冲到 150 以上被丢掉），
    # 于是「明明看得见箭头、读出来是 None」——2026-12-07 实机在太极广场卡死 5 轮。
    # 但某些帧箭头内部有空洞、确实需要闭运算填，所以两种都试。
    best = None
    for cand_mask in (mask, cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))):
        count, labels, stats, _cents = cv2.connectedComponentsWithStats(cand_mask, 8)
        for index in range(1, count):
            x, y, w, h, area = (int(v) for v in stats[index])
            if not (AREA_RANGE[0] <= area <= AREA_RANGE[1]):
                continue
            if not (8 <= w <= 60 and 8 <= h <= 60):
                continue
            if best is None or area > best[0]:
                best = (area, labels, index, x, y, w, h)
        if best is not None:
            break  # 原版掩码就能找到，不必再看闭运算版
    if best is None:
        return None
    _area, labels, index, x, y, w, h = best
    return (labels[y : y + h, x : x + w] == index).astype(np.uint8)


def arrow_mask(image) -> np.ndarray | None:
    """返回玩家箭头的掩码 patch。

    先在小地图中心的固定小窗里找（正常情况），找不到再退回整框搜索
    （界面缩放/分辨率变了时兜底，总比直接瞎掉好）。
    """
    x, y, w, h = ARROW_ROI
    if image.shape[0] >= y + h and image.shape[1] >= x + w:
        patch = _largest_blob(image[y : y + h, x : x + w])
        if patch is not None:
            got = mask_angle(patch)
            if got is not None and got[1] >= MIN_ELONGATION:
                return patch
    patch = _largest_blob(image)
    if patch is None:
        return None
    got = mask_angle(patch)
    if got is None or got[1] < MIN_ELONGATION:
        return None
    return patch


def mask_angle(patch: np.ndarray) -> tuple[float, float] | None:
    """返回 (角度, 扁平度)。角度 0=正上、顺时针为正。"""
    ys, xs = np.nonzero(patch)
    if len(xs) < 30:
        return None
    pts = np.stack([xs, ys], axis=1).astype(np.float64)
    centroid = pts.mean(axis=0)

    # 主成分分析求长轴
    centered = pts - centroid
    cov = np.cov(centered.T)
    values, vectors = np.linalg.eigh(cov)
    if values[-1] <= 0:
        return None
    axis = vectors[:, -1]  # 最大特征值对应长轴
    elongation = float(values[-1] / max(values[0], 1e-6))

    # 投影到长轴
    proj = centered @ axis
    lo, hi = np.percentile(proj, [5, 95])
    span = hi - lo
    if span < 6:
        return None

    # 两端各取 20% 的像素，比较它们沿垂直方向的宽度
    perp = centered @ np.array([-axis[1], axis[0]])
    end_low = np.abs(proj - lo) < span * 0.2
    end_high = np.abs(proj - hi) < span * 0.2
    if end_low.sum() < 5 or end_high.sum() < 5:
        return None
    width_low = float(np.ptp(perp[end_low])) if end_low.sum() > 1 else 0.0
    width_high = float(np.ptp(perp[end_high])) if end_high.sum() > 1 else 0.0

    # 窄的一端是箭尖：从宽端指向窄端
    if width_low < width_high:
        tip_dir = -axis if proj[np.argmax(end_low)] >= 0 else axis
        # 用投影符号直接定方向：窄端在 lo 侧，则朝向 = -axis
        tip_dir = -axis
    else:
        tip_dir = axis

    dx, dy = float(tip_dir[0]), float(tip_dir[1])
    angle = math.degrees(math.atan2(dx, -dy))
    return angle, elongation


class MinimapHeading:
    def __init__(self, box: tuple[int, int, int, int] = DEFAULT_BOX) -> None:
        self.box = box
        self._last: float | None = None

    def angle(self, frame, max_jump: float = 65.0) -> float | None:
        x, y, w, h = self.box
        patch = arrow_mask(frame[max(0, y) : y + h, max(0, x) : x + w])
        if patch is None:
            return self._last
        got = mask_angle(patch)
        if got is None:
            return self._last
        angle = got[0]
        if self._last is not None:
            delta = (angle - self._last + 180.0) % 360.0 - 180.0
            if abs(delta) > max_jump:
                return self._last
        self._last = angle
        return angle
