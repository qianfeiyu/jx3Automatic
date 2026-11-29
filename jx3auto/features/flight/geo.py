"""纯坐标飞行控制器（不依赖路引识别）。

为什么换掉路引：
  2026-11-17 实飞发现路引距离一会儿是 0、一会儿读不到，控制器被假数据带着乱走；
  而坐标读取有 84% 命中率，且直接给出三维信息。

坐标能提供什么：
  z / 1000            = 高度（米），准的
  √(Δx²+Δy²)          = 水平距离（游戏单位，绝对值未知比例，但**变化量可信**）

关键技巧：不换算单位也能控——只看「相对进度」：
  起飞时记下 dh0，progress = 1 - dh/dh0
  progress > DESCEND_PROGRESS → 已经飞过大半，该降落了
  dh 三秒内几乎不变（不到最小变化量）→ 已经到头顶了，也该降落
"""

from __future__ import annotations

import math
from typing import NamedTuple


class Pose(NamedTuple):
    x: float
    y: float
    z: float
    ts: float


def horizontal(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(float(b[0]) - float(a[0]), float(b[1]) - float(a[1]))


def height_meters(coord) -> float:
    """坐标 z 是毫米，换算成米。"""
    return float(coord.z) / 1000.0


def height_gap_meters(coord, target: dict) -> float:
    """当前高度比目标点高多少米（正数=更高）。"""
    return height_meters(coord) - float(target["z"]) / 1000.0


class ProgressTracker:
    """记录水平距离的下降进度，判断「该降落了」。"""

    def __init__(self, window: float = 3.0, min_change_ratio: float = 0.02) -> None:
        self.window = window
        self.min_change_ratio = min_change_ratio
        self.start_dh: float | None = None
        self.samples: list[tuple[float, float]] = []

    def reset(self) -> None:
        self.start_dh = None
        self.samples.clear()

    def update(self, now: float, dh: float) -> None:
        if self.start_dh is None:
            self.start_dh = max(dh, 1.0)
        self.samples.append((now, dh))
        while self.samples and now - self.samples[0][0] > self.window:
            self.samples.pop(0)

    @property
    def progress(self) -> float:
        if not self.start_dh:
            return 0.0
        current = self.samples[-1][1] if self.samples else self.start_dh
        return max(0.0, min(1.0, 1.0 - current / self.start_dh))

    def stalled(self, now: float) -> bool:
        """最近半个窗口内几乎没靠近，说明已经到了头顶（剩余距离全靠高度贡献）。

        只看最近半个窗口：整窗口会把「之前降过速」也算进去，导致永远判不出停滞。
        """
        if not self.start_dh:
            return False
        half = self.window / 2.0
        recent = [(t, dh) for t, dh in self.samples if now - t <= half]
        if len(recent) < 3 or now - recent[0][0] < half * 0.6:
            return False
        change = recent[0][1] - recent[-1][1]
        return change < self.start_dh * self.min_change_ratio
