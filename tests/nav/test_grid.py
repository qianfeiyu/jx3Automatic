"""GridMap：坐标换算与标记语义。"""

from jx3auto.features.nav.grid import CELL_UNITS, GridMap


def test_cell_roundtrip_center_is_inside_cell():
    grid = GridMap()
    x, y = 43069.0, 46890.0
    cell = grid.to_cell(x, y)
    cx, cy = grid.center(cell)
    assert grid.to_cell(cx, cy) == cell
    assert abs(cx - x) <= CELL_UNITS / 2 + 1
    assert abs(cy - y) <= CELL_UNITS / 2 + 1


def test_unknown_cells_are_passable():
    """没见过的地方必须当可走：我们只见过身边一小片，不能把没走过的当墙。"""
    grid = GridMap()
    assert grid.is_passable((9999, -9999)) is True


def test_block_and_hazard_both_block_passage():
    grid = GridMap()
    cell = grid.block(43069.0, 46890.0)
    assert grid.is_known_blocked(cell) and not grid.is_passable(cell)
    other = grid.mark_hazard(50000.0, 50000.0)
    assert not grid.is_passable(other)
    grid.unblock(43069.0, 46890.0)
    assert grid.is_passable(cell)


def test_dict_roundtrip():
    grid = GridMap()
    grid.block(1000.0, 2000.0)
    grid.mark_hazard(3000.0, 4000.0)
    again = GridMap.from_dict(grid.to_dict())
    assert again.blocked == grid.blocked
    assert again.hazard == grid.hazard
    assert again.cell_units == grid.cell_units
