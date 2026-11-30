"""在 GridMap 上做 A*：撞过的墙绕开走。

设计取舍：
- 8 方向，直走代价 1、斜走 1.414（切比雪夫几何），避免走出一堆锯齿
- 启发函数用 octile，和代价一致才不会退化成 Dijkstra
- 未知格一律当可走：我们只见过身边一小片，不能把没走过的当墙
- 找不到路就返回 None，由调用方决定「退回上一格」还是「换中间点」
"""

from __future__ import annotations

import heapq
import math
from collections import deque

from .grid import GridMap

# (dx, dy, 代价)
DIRECTIONS: tuple[tuple[int, int, float], ...] = (
    (1, 0, 1.0),
    (-1, 0, 1.0),
    (0, 1, 1.0),
    (0, -1, 1.0),
    (1, 1, math.sqrt(2)),
    (1, -1, math.sqrt(2)),
    (-1, 1, math.sqrt(2)),
    (-1, -1, math.sqrt(2)),
)

MAX_EXPAND = 20000


def octile(a: tuple[int, int], b: tuple[int, int]) -> float:
    dx = abs(a[0] - b[0])
    dy = abs(a[1] - b[1])
    return (dx + dy) + (math.sqrt(2) - 2) * min(dx, dy)


def nearest_passable(grid: GridMap, goal: tuple[int, int], *, limit: int = 200) -> tuple[int, int] | None:
    """终点被判成墙时，找最近的可走格当替代终点。

    为什么需要：目标点旁边往往就是墙，我们撞墙时很可能把那格也标了，
    于是「终点不可达」——但人其实只要走到旁边就行（2026-11-30 链 Runner
    第二次跑就栽在这：只学了 2 格墙，其中一格正好压在若兰本人的格上）。
    """
    if grid.is_passable(goal):
        return goal
    seen = {goal}
    queue = deque([goal])
    while queue and len(seen) < limit:
        cell = queue.popleft()
        for dx, dy, _cost in DIRECTIONS:
            nxt = (cell[0] + dx, cell[1] + dy)
            if nxt in seen:
                continue
            seen.add(nxt)
            if grid.is_passable(nxt):
                return nxt
            queue.append(nxt)
    return None


def find_path(
    grid: GridMap,
    start: tuple[int, int],
    goal: tuple[int, int],
    *,
    max_expand: int = MAX_EXPAND,
) -> list[tuple[int, int]] | None:
    """返回格子路径（含起点和终点）；走不通返回 None。"""
    if start == goal:
        return [start]
    if not grid.is_passable(goal):
        fallback = nearest_passable(grid, goal)
        if fallback is None:
            return None
        goal = fallback

    open_heap: list[tuple[float, int, tuple[int, int]]] = []
    counter = 0
    heapq.heappush(open_heap, (octile(start, goal), counter, start))
    came_from: dict[tuple[int, int], tuple[int, int]] = {}
    best_cost: dict[tuple[int, int], float] = {start: 0.0}

    expanded = 0
    while open_heap:
        _f, _n, cell = heapq.heappop(open_heap)
        if cell == goal:
            return _reconstruct(came_from, cell)
        expanded += 1
        if expanded > max_expand:
            return None

        base = best_cost[cell]
        for dx, dy, cost in DIRECTIONS:
            nxt = (cell[0] + dx, cell[1] + dy)
            if not grid.is_passable(nxt):
                continue
            new_cost = base + cost
            if new_cost >= best_cost.get(nxt, float("inf")):
                continue
            best_cost[nxt] = new_cost
            came_from[nxt] = cell
            counter += 1
            heapq.heappush(open_heap, (new_cost + octile(nxt, goal), counter, nxt))
    return None


def _reconstruct(came_from: dict, cell: tuple[int, int]) -> list[tuple[int, int]]:
    path = [cell]
    while cell in came_from:
        cell = came_from[cell]
        path.append(cell)
    path.reverse()
    return path


def simplify(path: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """去掉同方向上的中间点：走 10 格直线没必要分 10 次走。"""
    if len(path) <= 2:
        return list(path)
    out = [path[0]]
    # 注意：方向要拿「原路径上的前后两点」算，不能拿 out[-1]——中间点被跳过之后，
    # 用 out[-1] 算出来的方向是错的，会把该合并的点留下（写测试时踩到过）。
    for index in range(1, len(path) - 1):
        d1 = (path[index][0] - path[index - 1][0], path[index][1] - path[index - 1][1])
        d2 = (path[index + 1][0] - path[index][0], path[index + 1][1] - path[index][1])
        if d1 != d2:
            out.append(path[index])
    out.append(path[-1])
    return out


def path_world(grid: GridMap, start_xy: tuple[float, float], goal_xy: tuple[float, float]) -> list[tuple[float, float]] | None:
    """便捷入口：世界坐标进、世界坐标出（格子中心的坐标）。"""
    start = grid.to_cell(*start_xy)
    goal = grid.to_cell(*goal_xy)
    cells = find_path(grid, start, goal)
    if cells is None:
        return None
    return [grid.center(cell) for cell in simplify(cells)]
