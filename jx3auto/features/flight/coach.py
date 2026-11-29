"""路引教练：按「距离目标多远」给飞行建议。

方案 B 的验证逻辑（2026-11-13 与主人商定）：
接一个任务 → 从远处飞向路引 → 看建议和实际操作是否一致。

分档依据是「还剩多少尺」，因为路引只给水平距离；高度只作参考，不参与决策
（目标点的高度要等接近到 50 尺内才知道，那时已经该降了）。
"""

from __future__ import annotations

# 分档阈值按实测校准（2026-11-15 教练记录）：
# 主人实际在 469 尺处到达高度峰值、随后一路下降，所以「该降了」要比原来早得多。
FAR = 700.0     # 超过这个距离：保持高度巡航
NEAR = 400.0    # 低于这个距离：开始压高度（实测主人 469 尺就开始降）
ARRIVE = 50.0   # 低于这个距离：算到了

# 近处（<250 尺）路引图标会变形、检测不稳，所以记最后一次读到的距离兜底
CLOSE_FALLBACK = 250.0
CLOSE_TIMEOUT = 2.0  # 路引消失超过这么久、且上次已经很近 → 认为到了


class Tracker:
    """记住最后一次有效距离，用于近处丢失时兜底。"""

    def __init__(self) -> None:
        self.last_distance: float | None = None
        self.last_seen = 0.0

    def update(self, distance: float | None, now: float) -> float | None:
        if distance is not None:
            self.last_distance = distance
            self.last_seen = now
            return distance
        if (
            self.last_distance is not None
            and self.last_distance <= CLOSE_FALLBACK
            and now - self.last_seen >= CLOSE_TIMEOUT
        ):
            return self.last_distance
        return None


def advise(distance: float | None, height: float | None = None, stage: int = 0) -> str:
    """给一句人话建议。height/stage 目前只用于日志，不参与判断。"""
    if distance is None:
        return "没看到路引（离目标太远或被遮挡）"
    if distance <= ARRIVE:
        return "到目标了，可以降落"
    if distance <= NEAR:
        return f"该降了：还剩 {distance:.0f} 尺，按 S6（-5.4 米）或 T5（-16.8 米）压高度"
    if distance <= FAR:
        return f"准备下降：剩 {distance:.0f} 尺，先保持高度，接近 {NEAR:.0f} 尺再降"
    return f"距离还远（{distance:.0f} 尺）：保持高度飞，T3 平飞巡航，别提前降"
