"""A*：能不能绕墙、能不能进凹角、进不去的能不能说进不去。"""

from jx3auto.features.nav.astar import find_path, path_world, simplify
from jx3auto.features.nav.grid import GridMap


def test_straight_path_when_nothing_blocks():
    grid = GridMap()
    path = find_path(grid, (0, 0), (5, 0))
    assert path is not None
    assert path[0] == (0, 0) and path[-1] == (5, 0)
    assert len(path) == 6          # 直走 5 步


def test_wall_with_gap_goes_through_the_gap():
    """一堵竖墙只在 y=3 留了个缺口，必须从缺口过。"""
    grid = GridMap()
    for y in range(-5, 6):
        if y != 3:
            grid.blocked.add((3, y))
    path = find_path(grid, (0, 0), (6, 0))
    assert path is not None
    assert (3, 3) in path           # 穿过缺口
    assert all((x, y) != (3, 0) for x, y in path)   # 没穿墙


def test_concave_trap_can_be_escaped():
    """把自己关在凹形里（三面墙、开口朝上），应该能绕出去。"""
    grid = GridMap()
    # 以 (0,0) 为底的凹形：左右和下方是墙
    for x in (-2, -1, 0, 1, 2):
        grid.blocked.add((x, -2))
    for y in (-2, -1, 0, 1):
        grid.blocked.add((-2, y))
        grid.blocked.add((2, y))
    path = find_path(grid, (0, 0), (0, 3))
    assert path is not None
    assert path[-1] == (0, 3)


def test_enclosed_goal_returns_none():
    grid = GridMap()
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        grid.blocked.add((5 + dx, 5 + dy))
    assert find_path(grid, (0, 0), (5, 5)) is None


def test_simplify_removes_collinear_points():
    path = [(0, 0), (0, 1), (0, 2), (0, 3), (1, 3)]
    assert simplify(path) == [(0, 0), (0, 3), (1, 3)]


def test_path_world_converts_back_to_coordinates():
    grid = GridMap()
    out = path_world(grid, (1000.0, 2000.0), (3000.0, 2000.0))
    assert out is not None
    assert out[0] == grid.center(grid.to_cell(1000.0, 2000.0))
    assert out[-1] == grid.center(grid.to_cell(3000.0, 2000.0))


def test_blocked_goal_falls_back_to_nearest_passable():
    """目标点自己被标成墙时不能直接放弃——退到旁边那格走过去就行。

    2026-11-30 真实踩到：只学了 2 格墙，其中一格正好压在「若兰本人」的格上，
    整条链因此卡在「已知区域内走不通」。
    """
    from jx3auto.features.nav.astar import nearest_passable

    grid = GridMap()
    grid.blocked.add((10, 10))
    assert nearest_passable(grid, (10, 10)) is not None
    assert grid.is_passable(nearest_passable(grid, (10, 10)))

    path = find_path(grid, (0, 0), (10, 10))
    assert path is not None
    # 终点会被换到旁边一格
    assert path[-1] != (10, 10)


def test_nearest_passable_returns_goal_when_free():
    from jx3auto.features.nav.astar import nearest_passable

    grid = GridMap()
    assert nearest_passable(grid, (3, 4)) == (3, 4)
