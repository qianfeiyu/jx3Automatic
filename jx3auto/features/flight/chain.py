"""自动切链：把一段连续录制的画面切成「一条飞行链」。

为什么要切：一集 30 秒里往往混着「起飞→飞→落地→再起飞」，距离和高度对不齐，
滑翔比算出来能从 104 漂到 1681。切成一链一集之后，「水平距离 / 高度下降」才有意义。

判定只看阶段字有没有出现：
  出现 → 这一条开始了
  消失超过 end_gap 秒 → 这条结束了（中间短暂闪断不算）
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ChainSplitter:
    end_gap: float = 0.8      # 阶段字消失多久算落地
    min_duration: float = 1.5  # 短于这个时长的链丢掉（多半是误认）
    active: bool = False
    start_t: float = 0.0
    last_seen: float = 0.0
    count: int = 0
    _pending_end: float | None = field(default=None, repr=False)

    def update(self, stage: int, now: float) -> str:
        """返回 'start' / 'continue' / 'end' / 'idle'。"""
        if stage != 0:
            self.last_seen = now
            self._pending_end = None
            if not self.active:
                self.active = True
                self.start_t = now
                self.count += 1
                return "start"
            return "continue"

        if not self.active:
            return "idle"

        # 阶段字消失了：先给一点宽限，避免一闪而过的遮挡把链切断
        if now - self.last_seen < self.end_gap:
            return "continue"

        self.active = False
        duration = self.last_seen - self.start_t
        if duration < self.min_duration:
            # 太短，当误认处理：这条不算
            self.count -= 1
            self._pending_end = None
            return "idle"
        return "end"

    @property
    def duration(self) -> float:
        return self.last_seen - self.start_t
