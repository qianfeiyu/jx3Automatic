"""规划式行走的纯逻辑：航点挑选与标墙位置。"""

from jx3auto.features.nav.grid import GridMap
from jx3auto.features.nav.plan import (
    block_point_ahead,
    block_point_ahead_unless_goal,
    next_waypoint,
    path_goal_index,
    wall_cell_ahead,
)


def test_next_waypoint_skips_points_too_close():
    path = [(0.0, 0.0), (50.0, 0.0), (400.0, 0.0), (900.0, 0.0)]
    # min_step=325 会把前两个「太近」的点跳过
    assert next_waypoint(path, (0.0, 0.0), 325.0) == (400.0, 0.0)


def test_next_waypoint_falls_back_to_last_point():
    path = [(0.0, 0.0), (10.0, 0.0), (20.0, 0.0)]
    assert next_waypoint(path, (0.0, 0.0), 325.0) == (20.0, 0.0)


def test_next_waypoint_handles_empty_and_single():
    assert next_waypoint([], (0.0, 0.0), 325.0) is None
    assert next_waypoint([(5.0, 5.0)], (0.0, 0.0), 325.0) == (5.0, 5.0)


def test_block_point_ahead_marks_the_cell_in_front():
    grid = GridMap()           # 325 单位一格
    here = (1000.0, 2000.0)
    toward = (2000.0, 2000.0)  # 正东
    cell = block_point_ahead(grid, here, toward)
    # 前方一格（约 5 尺）被标记，自己脚下那格不能标
    assert cell == grid.to_cell(1000.0 + 325.0, 2000.0)
    assert grid.to_cell(*here) not in grid.blocked


def test_block_point_ahead_never_blocks_own_cell():
    """格子边界附近很容易把自己的立足点标成墙，这里必须防住。"""
    grid = GridMap()
    # 站在格子最右边缘朝东，1 倍距离会落回自己这格
    here = (324.0, 100.0)
    toward = (1000.0, 100.0)
    cell = block_point_ahead(grid, here, toward)
    assert cell != grid.to_cell(*here)
    assert grid.to_cell(*here) not in grid.blocked


def test_wall_cell_ahead_only_computes():
    grid = GridMap()
    cell = wall_cell_ahead(grid, (1000.0, 2000.0), (2000.0, 2000.0))
    assert cell == grid.to_cell(1325.0, 2000.0)
    assert grid.blocked == set()


def test_block_point_ahead_unless_goal_refuses_to_mark_the_goal_cell():
    """2026-12-26：柒柒那一格曾被标成墙，之后每次都在她周围绕远路。"""
    grid = GridMap()
    goal = (24719.0, 12443.0)
    here = (24400.0, 12443.0)          # 目标西边一格（站在 75,38），朝东走
    assert block_point_ahead_unless_goal(grid, here, goal, goal) is None
    assert grid.blocked == set()
    assert grid.is_passable(grid.to_cell(*goal))


def test_block_point_ahead_unless_goal_still_marks_other_cells():
    grid = GridMap()
    goal = (24719.0, 12443.0)
    here = (24400.0, 12443.0)
    cell = block_point_ahead_unless_goal(grid, here, (24400.0, 13000.0), goal)
    assert cell == (75, 39)
    assert cell in grid.blocked


def test_path_goal_index_skips_waypoints_within_step():
    """航点间距约 310 单位：步长 800 时一轮能瞄到后面第二个航点。"""
    pts = [(0.0, 0.0), (310.0, 0.0), (620.0, 0.0), (930.0, 0.0)]
    assert path_goal_index(pts, 0, (0.0, 0.0), 800.0) == 2
    assert path_goal_index(pts, 0, (0.0, 0.0), 500.0) == 1


def test_path_goal_index_respects_corner_tolerance():
    pts = [(0.0, 0.0), (300.0, 0.0), (600.0, 300.0)]
    # 中间航点离直线 (0,0)->(600,300) 134 单位 > 120：不抄近路
    assert path_goal_index(pts, 0, (0.0, 0.0), 1000.0, corner_tol=120.0) == 1
    assert path_goal_index(pts, 0, (0.0, 0.0), 1000.0, corner_tol=200.0) == 2


def test_path_goal_index_stops_at_unjumped_jump_point():
    pts = [(0.0, 0.0), (310.0, 0.0), (620.0, 0.0)]
    assert path_goal_index(pts, 0, (0.0, 0.0), 1000.0, jumps={2}) == 1
    assert path_goal_index(pts, 0, (0.0, 0.0), 1000.0, jumps={2}, jumped={2}) == 2
    assert path_goal_index(pts, 2, (620.0, 0.0), 1000.0, jumps={2}) == 2


def test_path_goal_index_clamps_edges():
    pts = [(0.0, 0.0), (310.0, 0.0)]
    assert path_goal_index(pts, 99, (0.0, 0.0), 800.0) == 1
    assert path_goal_index([], 0, (0.0, 0.0), 800.0) == 0
