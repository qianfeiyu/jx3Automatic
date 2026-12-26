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


def path_goal_index(
    waypoints: list[tuple[float, float]],
    start_index: int,
    here_xy: tuple[float, float],
    step_units: float,
    *,
    corner_tol: float = 120.0,
    jumps: set[int] | None = None,
    jumped: set[int] | None = None,
) -> int:
    """航点路径模式下，这一轮一口气瞄到前方第几个航点（走得更远、少停几次）。

    2026-12-26：以前每轮只瞄当前航点（间距约 310 单位≈4.7 尺，走 1 秒就停），
    一轮里停下来读坐标/朝向的开销比走路还久。现在在 step_units 之内往前多看几个：
    - 中间航点离「这里→候选航点」这条直线的偏离不超过 corner_tol（不抄近路撞墙）；
    - 没跳过的跳跃点不跨过（走到跟前要停下来跳）。
    返回目标航点的下标（>= start_index）。
    """
    if not waypoints:
        return 0
    start_index = max(0, min(start_index, len(waypoints) - 1))
    if jumps and start_index in jumps and not (jumped and start_index in jumped):
        return start_index
    goal = start_index
    ax, ay = here_xy
    for j in range(start_index + 1, len(waypoints)):
        bx, by = waypoints[j]
        if math.hypot(bx - ax, by - ay) > step_units:
            break
        if jumps and j in jumps and not (jumped and j in jumped):
            break
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        if length > 1e-6 and any(
            abs((waypoints[k][0] - ax) * dy - (waypoints[k][1] - ay) * dx) / length > corner_tol
            for k in range(start_index + 1, j)
        ):
            break
        goal = j
    return goal


def wall_cell_ahead(
    grid: GridMap,
    here_xy: tuple[float, float],
    toward_xy: tuple[float, float],
    *,
    distance: float | None = None,
) -> tuple[int, int]:
    """算出「正前方那一格」是哪一格（只算不改图，调用方自己决定要不要标）。

    撞住的时候，障碍在**前方**，不在脚下——脚下这一格是站得住的。
    如果前方一格恰好又算回自己这一格（格子比步子大很多时会出现），
    就把距离放大一档，避免把自己的立足点封死。
    """
    radius = grid.cell_units if distance is None else distance
    dx, dy = toward_xy[0] - here_xy[0], toward_xy[1] - here_xy[1]
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return grid.to_cell(here_xy[0], here_xy[1])
    unit_x, unit_y = dx / length, dy / length

    mine = grid.to_cell(here_xy[0], here_xy[1])
    for factor in (1.0, 1.6, 2.4):
        point = (here_xy[0] + unit_x * radius * factor, here_xy[1] + unit_y * radius * factor)
        cell = grid.to_cell(*point)
        if cell != mine:
            return cell
    # 三个候选都还是自己这一格：退而求其次，取自己这格之外最远那个
    return grid.to_cell(here_xy[0] + unit_x * radius * 2.4, here_xy[1] + unit_y * radius * 2.4)


def block_point_ahead(
    grid: GridMap,
    here_xy: tuple[float, float],
    toward_xy: tuple[float, float],
    *,
    distance: float | None = None,
) -> tuple[int, int]:
    """把「正前方那一格」标记成墙，返回被标记的格子。"""
    cell = wall_cell_ahead(grid, here_xy, toward_xy, distance=distance)
    grid.blocked.add(cell)
    return cell


def block_point_ahead_unless_goal(
    grid: GridMap,
    here_xy: tuple[float, float],
    toward_xy: tuple[float, float],
    goal_xy: tuple[float, float],
) -> tuple[int, int] | None:
    """撞住时标墙，但候选格就是目标格时不标（返回 None）。

    2026-12-26：站在柒柒 5 尺外朝她走、一步没动，就把「柒柒那一格」标成墙；
    之后每次走到附近都只能绕去邻格，越绕越远，还一路把柒柒周围标满。
    目标坐标是真值，目标格不能因为一次没走动就被当成墙。
    """
    cell = wall_cell_ahead(grid, here_xy, toward_xy)
    if cell == grid.to_cell(*goal_xy):
        return None
    grid.blocked.add(cell)
    return cell
