"""局部网格地图：把世界坐标切成小格子，记录「哪儿走过、哪儿撞过」。

为什么要它（2026-11-29 定的方案）：
    剑三里墙、箱子、台阶到处是，靠「朝目标直线走」永远会被卡住。但我们有别人
    没有的东西——**精确坐标**。所以不必识别图像，靠「撞住了」就能建图：

        走一格 → 读坐标 → 没位移 = 这一格是墙，标记
        下次走到附近，A* 自动绕开

5 尺一格的理由：我们的定位精度约 ±2 尺，格子再小就会被噪声误判；
格子太大又绕不过窄缝（比如院墙缺口正好 10 尺）。

为什么记忆可以长期有效（主人 2026-11-30 确认）：**NPC 和玩家没有碰撞箱，可以直接
穿过去**，所以能撞住的只有地形和物件——它们不会变，记下的墙体不会过期。
（这条也解释了为什么撞住一定意味着「地形问题」，不是被别的角色挡了。）
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 一个格子多少世界单位。65 单位 = 1 尺，所以 325 = 5 尺
CELL_UNITS = 325.0


@dataclass
class GridMap:
    """小块区域的通行性记忆。

    ``blocked`` 是靠**撞墙**学到的实心格，``hazard`` 是「能走但危险」的格
    （悬崖边、落差大的地方——掉下去会死，所以当作不可走）。
    """

    cell_units: float = CELL_UNITS
    blocked: set[tuple[int, int]] = field(default_factory=set)
    hazard: set[tuple[int, int]] = field(default_factory=set)

    # --- 坐标换算 ---------------------------------------------------------
    def to_cell(self, x: float, y: float) -> tuple[int, int]:
        return int(x // self.cell_units), int(y // self.cell_units)

    def center(self, cell: tuple[int, int]) -> tuple[float, float]:
        """格子中心的世界坐标（走到中心最不容易卡在缝里）。"""
        return (cell[0] + 0.5) * self.cell_units, (cell[1] + 0.5) * self.cell_units

    # --- 标记 -------------------------------------------------------------
    def block(self, x: float, y: float) -> tuple[int, int]:
        cell = self.to_cell(x, y)
        self.blocked.add(cell)
        return cell

    def mark_hazard(self, x: float, y: float) -> tuple[int, int]:
        cell = self.to_cell(x, y)
        self.hazard.add(cell)
        return cell

    def unblock(self, x: float, y: float) -> None:
        """误判时撤销（比如只是地形起伏、跳一下就过去了）。"""
        self.blocked.discard(self.to_cell(x, y))

    # --- 查询 -------------------------------------------------------------
    def is_known_blocked(self, cell: tuple[int, int]) -> bool:
        return cell in self.blocked or cell in self.hazard

    def is_passable(self, cell: tuple[int, int]) -> bool:
        """未知格视为可走——这是关键：我们只见过很小一片，不能把没见过当墙。"""
        return not self.is_known_blocked(cell)

    # --- 持久化（留给以后记忆化用）----------------------------------------
    def to_dict(self) -> dict:
        return {
            "cell_units": self.cell_units,
            "blocked": sorted([list(c) for c in self.blocked]),
            "hazard": sorted([list(c) for c in self.hazard]),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "GridMap":
        return cls(
            cell_units=float(data.get("cell_units", CELL_UNITS)),
            blocked={tuple(c) for c in data.get("blocked", [])},
            hazard={tuple(c) for c in data.get("hazard", [])},
        )
