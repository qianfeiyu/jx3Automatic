"""规划式行走的纯逻辑：选下一个航点、判断该把哪一格标成墙。

抽出来是因为这两件事**最容易写错又最难在实机上观察**：航点选错会原地打转，
标墙标错会把自己的立足点封死。放纯函数里能先用单测钉死。
"""

from __future__ import annotations

import math

from .grid import GridMap


def next_waypoint(
    path: list[tuple[float, float]],
    current_xy: tuple[float, float],
    min_step: float,
) -> tuple[float, float] | None:
    """从规划出的路径里挑下一个要走的点。

    太近的点跳过（离自己不到 min_step 会一直抖、走不动），
    全都太近就用终点。路径里第一个点是自己的位置，所以从 1 开始看。
    """
    if not path:
        return None
    if len(path) == 1:
        return path[0]
    for point in path[1:]:
        if math.hypot(point[0] - current_xy[0], point[1] - current_xy[1]) > min_step:
            return point
    return path[-1]


def block_point_ahead(
    grid: GridMap,
    here_xy: tuple[float, float],
    toward_xy: tuple[float, float],
    *,
    distance: float | None = None,
) -> tuple[int, int]:
    """把「正前方那一格」标记成墙，返回被标记的格子。

    撞住的时候，障碍在**前方**，不在脚下——脚下这一格是站得住的。
    如果前方一格恰好又算回自己这一格（格子比步子大很多时会出现），
    就把距离放大一档，避免把自己的立足点封死。
    """
    radius = grid.cell_units if distance is None else distance
    dx, dy = toward_xy[0] - here_xy[0], toward_xy[1] - here_xy[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return grid.block(here_xy[0], here_xy[1])
    unit_x, unit_y = dx / length, dy / length

    mine = grid.to_cell(here_xy[0], here_xy[1])
    for factor in (1.0, 1.6, 2.4):
        point = (here_xy[0] + unit_x * radius * factor, here_xy[1] + unit_y * radius * factor)
        cell = grid.to_cell(*point)
        if cell != mine:
            grid.blocked.add(cell)
            return cell
    # 三个候选都还是自己这一格：退而求其次，标记自己这格之外最远那个
    cell = grid.to_cell(here_xy[0] + unit_x * radius * 2.4, here_xy[1] + unit_y * radius * 2.4)
    grid.blocked.add(cell)
    return cell
