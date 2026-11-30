"""规划式行走的纯逻辑：航点挑选与标墙位置。"""

from jx3auto.features.nav.grid import GridMap
from jx3auto.features.nav.plan import block_point_ahead, next_waypoint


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
