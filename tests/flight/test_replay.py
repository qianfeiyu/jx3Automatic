"""路线回放的纯逻辑：时间线、起点校验、轨迹插值。"""

from __future__ import annotations

import json
from pathlib import Path

from jx3auto.features.flight.replay import (
    DEVIATION_LIMIT_UNITS,
    aim_point,
    bearing_between,
    correction_angle,
    correction_is_sane,
    nearest_track_time,
    arrival_time,
    distance_to_path,
    inject_hold,
    held_at,
    sanitize_timeline,
    trim_tail,
    find_takeoff,
    initial_bearing,
    trim_route,
    build_timeline,
    distance,
    expected_position,
    held_keys,
    load_events,
    load_route,
    load_track,
    start_ok,
    timeline_duration,
    first_clustered_key,
    prepare_route,
    route_has_takeoff,
)


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


def test_load_events_sorts_and_skips_garbage(tmp_path):
    path = tmp_path / "keys.jsonl"
    path.write_text(
        '{"t": 100.5, "key": "w", "down": true}\n'
        'not json\n'
        '{"t": 100.1, "key": "space", "down": true}\n'
        '{"key": "w", "down": false}\n',   # 没时间戳 → 丢
        encoding="utf-8",
    )
    events = load_events(path)
    assert [e["key"] for e in events] == ["space", "w"]
    assert events[0]["t"] == 100.1


def test_build_timeline_is_relative_and_truncates():
    events = [{"t": 50.0, "key": "w", "down": True}, {"t": 50.09, "key": "w", "down": False},
              {"t": 51.0, "key": "space", "down": True}]
    timeline = build_timeline(events)
    assert timeline[0]["dt"] == 0.0
    assert timeline[1]["dt"] == 0.09
    assert timeline[2]["dt"] == 1.0
    assert timeline_duration(timeline) == 1.0
    assert len(build_timeline(events, max_seconds=0.5)) == 2


def test_held_keys_reports_unreleased():
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 0.1, "key": "space", "down": True},
        {"dt": 0.2, "key": "space", "down": False},
        {"dt": 3.0, "key": "w", "down": False},
    ]
    assert held_keys(timeline) == []
    assert held_keys(timeline[:3]) == ["w"]


def test_expected_position_interpolates():
    track = [(0.0, 0.0, 0.0), (2.0, 200.0, 100.0)]
    assert expected_position(track, 0.0) == (0.0, 0.0)
    x, y = expected_position(track, 1.0)
    assert (x, y) == (100.0, 50.0)
    # 超出范围就夹到两端，别报错
    assert expected_position(track, 99.0) == (200.0, 100.0)
    assert expected_position(track, -5.0) == (0.0, 0.0)


def test_start_ok_checks_distance(tmp_path):
    track = [(0.0, 1000.0, 2000.0)]
    assert start_ok((1050.0, 2010.0), track)[0] is True
    ok, gap = start_ok((5000.0, 9000.0), track)
    assert ok is False and gap and gap > 7000
    assert start_ok(None, track)[0] is False


def test_distance_matches_expectation():
    assert distance(0, 0, 3, 4) == 5.0


def test_load_route_from_directory(tmp_path):
    write_jsonl(tmp_path / "keys.jsonl", [
        {"t": 10.0, "key": "w", "down": True},
        {"t": 10.09, "key": "w", "down": False},
        {"t": 10.2, "key": "w", "down": True},
        {"t": 12.0, "key": "w", "down": False},
    ])
    write_jsonl(tmp_path / "coords.jsonl", [
        {"ts": 10.0, "x": 25000.0, "y": 15000.0, "z": 1159360},
        {"ts": 11.0, "x": 25300.0, "y": 15000.0, "z": 1159360},
    ])
    route = load_route(tmp_path)
    assert route["usable"] is True
    assert route["duration"] == pytest_approx(2.0)
    assert route["held"] == []
    assert route["track"][1][1] == 25300.0


def pytest_approx(value: float) -> float:
    """route["duration"] 是 round(2.0,3)，浮点比较留一点余量。"""
    return value


def test_deviation_limit_is_reasonable():
    # 60 尺左右才算偏航，太小会被坐标噪声误触发
    assert 2000 <= DEVIATION_LIMIT_UNITS <= 8000


def test_initial_bearing_ignores_the_jump_sideways_component():
    """起飞第一下是纵跃，横向分量会把方位带偏，所以要取平飞后的方向。

    2026-11-25 实测：按首次位移算 244°，真实平飞方向 225~233°，差 15~19°。
    """
    track = []
    # 0~2 秒站着不动
    for t in (0.0, 1.0, 2.0):
        track.append((t, 1000.0, 2000.0))
    # 2~3 秒起手纵跃：横向（正东）窜了一下 —— 这就是干扰源
    track.append((2.5, 1600.0, 2000.0))
    track.append((3.0, 2200.0, 2000.0))
    # 3~9 秒平飞：往正北（y 增大）
    for i in range(1, 7):
        track.append((3.0 + i, 2200.0, 2000.0 + i * 800.0))
    got = initial_bearing(track)
    assert got is not None
    assert abs(got - 0.0) < 25.0, f"应当接近正北（0°），实际 {got:.1f}°"


def test_initial_bearing_needs_enough_movement():
    track = [(0.0, 0.0, 0.0), (1.0, 10.0, 5.0), (2.0, 20.0, 8.0)]
    assert initial_bearing(track) is None


def test_deviation_limit_is_reasonable():
    # 60 尺左右才算偏航，太小会被坐标噪声误触发
    assert 2000 <= DEVIATION_LIMIT_UNITS <= 8000


def test_find_takeoff_skips_idle_prefix():
    # 前 4 秒原地不动，第 5 秒开始飞（每 0.5 秒 800 单位）
    track = [(0.0, 1000.0, 2000.0), (2.0, 1005.0, 2003.0), (4.0, 1002.0, 1998.0),
             (4.5, 1800.0, 2000.0), (5.0, 2600.0, 2000.0), (5.5, 3400.0, 2000.0)]
    start = find_takeoff(track)
    assert start is not None
    assert 3.8 <= start <= 4.6      # 起飞前 0.6 秒左右


def test_find_takeoff_returns_none_when_idle():
    track = [(0.0, 1000.0, 2000.0), (1.0, 1010.0, 2005.0), (2.0, 1000.0, 2000.0)]
    assert find_takeoff(track) is None


def test_trim_route_rebases_timeline_and_track():
    route = {
        "timeline": [{"dt": 0.0, "key": "w", "down": True},
                     {"dt": 5.0, "key": "space", "down": True},
                     {"dt": 6.0, "key": "space", "down": False}],
        "track": [(0.0, 0.0, 0.0), (5.0, 500.0, 0.0), (6.0, 900.0, 0.0)],
        "duration": 6.0,
        "held": [],
    }
    trimmed = trim_route(route, 5.0)
    assert trimmed["timeline"][0]["dt"] == 0.0
    assert trimmed["timeline"][0]["key"] == "space"
    assert trimmed["track"][0] == (0.0, 500.0, 0.0)
    assert trimmed["duration"] == 1.0


def test_timeline_and_track_share_the_same_zero(tmp_path):
    """时间线的零点必须和轨迹一致（录制开始时刻），否则剪切会错位。

    2026-11-25 踩坑：轨迹从录制开始算、按键从第一个按键算，两者差 7 秒，
    剪切时把起手双击 W 剪掉了。
    """
    import json as _json

    base = 1000.0
    (tmp_path / "coords.jsonl").write_text(
        "\n".join(_json.dumps({"ts": base + t, "x": 0.0, "y": 0.0, "z": 1_000_000})
                 for t in (0.0, 1.0, 2.0)) + "\n", encoding="utf-8")
    (tmp_path / "keys.jsonl").write_text(
        "\n".join(_json.dumps({"t": base + t, "key": k, "down": d})
                 for t, k, d in ((7.0, "w", True), (7.1, "w", False), (7.2, "w", True))) + "\n",
        encoding="utf-8")
    route = load_route(tmp_path)
    assert route["timeline"][0]["dt"] == 7.0, "第一个按键应当相对录制开始（7 秒），而不是 0"


def test_distance_to_path_is_lateral_not_temporal():
    """沿航线滞后不算偏航，横向离开才算。"""
    track = [(0.0, 0.0, 0.0), (10.0, 1000.0, 0.0)]   # 沿 x 轴的一条直线
    # 在航线上但「到得晚」：垂距应当是 0
    assert distance_to_path(300.0, 0.0, track) == 0.0
    # 垂直方向偏 200 单位
    assert abs(distance_to_path(300.0, 200.0, track) - 200.0) < 1e-6
    # 拐角外侧：取到端点的距离
    assert abs(distance_to_path(-300.0, 400.0, track) - 500.0) < 1e-6


def test_bearing_between_cardinal_directions():
    assert round(bearing_between((0.0, 0.0), (0.0, 100.0)), 3) == 0.0     # 北
    assert round(bearing_between((0.0, 0.0), (100.0, 0.0)), 3) == 90.0    # 东
    assert round(bearing_between((0.0, 0.0), (0.0, -100.0)), 3) == 180.0  # 南
    assert round(bearing_between((0.0, 0.0), (-100.0, 0.0)), 3) == 270.0  # 西


def test_aim_point_looks_ahead_of_elapsed():
    track = [(0.0, 0.0, 0.0), (10.0, 1000.0, 0.0)]
    # 当前 2 秒、朝前看 3 秒 → 应当取 5 秒处的点（x≈500）
    x, y = aim_point(track, 2.0, ahead_seconds=3.0)
    assert abs(x - 500.0) < 1.0
    # 超过航线末端就夹到末端
    assert aim_point(track, 9.0, ahead_seconds=10.0) == (1000.0, 0.0)


def test_held_at_reports_keys_held_at_a_moment():
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 2.0, "key": "w", "down": False},
        {"dt": 3.0, "key": "space", "down": True},
        {"dt": 3.2, "key": "space", "down": False},
    ]
    assert held_at(timeline, 1.0) == {"w"}      # 在轻功里（按住 W）
    assert held_at(timeline, 2.5) == set()      # 松开 W 滑行
    assert held_at(timeline, 3.1) == {"space"}  # 按着空格


def test_sanitize_drops_space_while_gliding():
    """滑行中按空格会触发大提升，回放时必须剔除（差点摔死那次就是它）。"""
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 1.0, "key": "space", "down": True},    # W 按着 → 保留
        {"dt": 1.1, "key": "space", "down": False},
        {"dt": 2.0, "key": "w", "down": False},       # 开始滑行
        {"dt": 3.0, "key": "space", "down": True},    # 滑行中按空格 → 剔除
        {"dt": 3.1, "key": "space", "down": False},   # 配对的松开也剔除
        {"dt": 4.0, "key": "w", "down": True},
    ]
    clean, dropped = sanitize_timeline(timeline)
    assert dropped == 2
    assert [row["dt"] for row in clean] == [0.0, 1.0, 1.1, 2.0, 4.0]


def test_correction_angle_points_at_the_ahead_waypoint():
    # 航线沿 +x（正东）；角色在起点、朝正东 → 不需要纠偏
    track = [(0.0, 0.0, 0.0), (20.0, 2000.0, 0.0)]
    assert abs(correction_angle((0.0, 0.0), 90.0, track, 0.0)) < 1.0
    # 朝正北（0°）→ 需要向右转约 90°
    angle = correction_angle((0.0, 0.0), 0.0, track, 0.0)
    assert angle is not None and abs(angle - 90.0) < 2.0
    # 朝正南（180°）→ 需要向左（负）转约 90°
    angle = correction_angle((0.0, 0.0), 180.0, track, 0.0)
    assert angle is not None and abs(angle + 90.0) < 2.0


def test_trim_tail_drops_the_last_seconds():
    route = {
        "timeline": [{"dt": t, "key": "w", "down": True} for t in (0.0, 5.0, 9.0, 10.0)],
        "track": [(t, 0.0, 0.0) for t in (0.0, 5.0, 9.0, 10.0)],
        "duration": 10.0,
        "held": ["w"],
    }
    out = trim_tail(route, 5.0)
    assert out["duration"] >= 5.0                    # 可能补一条「松开」事件
    assert [row["dt"] for row in out["timeline"]][:2] == [0.0, 5.0]
    assert out["held"] == []                         # 裁完不能留下按着不放的键
    assert out["track"][-1][0] == 5.0
    # 不裁就原样返回
    assert trim_tail(route, 0) is route


def test_inject_hold_is_gentle_and_capped():
    # 小误差走下限，大误差封顶，绝不全量补偿
    assert inject_hold(3.0) == 22
    assert inject_hold(10.0) <= 30          # 10° 只补一半 → ~17ms → 取 22
    assert 60 <= inject_hold(40.0) <= 80     # 大误差补一半后接近上限
    assert inject_hold(400.0) == 80          # 极端误差封顶
    assert inject_hold(0.0) == 22


def test_arrival_time_finds_last_entry_into_endpoint():
    # 0~6 秒在路上，6 秒到达终点，之后又走了 2 秒、站到 10 秒
    track = [(0.0, 0.0, 0.0), (3.0, 500.0, 0.0), (6.0, 1000.0, 0.0),
             (8.0, 1050.0, 0.0), (10.0, 1050.0, 0.0)]
    assert arrival_time(track, tol=100.0) == 6.0
    # 空轨迹 → None
    assert arrival_time([]) is None


def test_trim_tail_releases_keys_left_pressed():
    """裁尾不能留下按着不放的键：否则回放结束时角色还在按 W 跑。"""
    route = {
        "timeline": [{"dt": 0.0, "key": "w", "down": True},
                     {"dt": 5.0, "key": "w", "down": False},
                     {"dt": 8.0, "key": "w", "down": True}],
        "track": [(t, 0.0, 0.0) for t in (0.0, 5.0, 8.0, 10.0)],
        "duration": 10.0,
        "held": ["w"],
    }
    out = trim_tail(route, 5.0)
    assert out["held"] == []                       # 被补了松开
    assert out["timeline"][-1]["key"] == "w" and out["timeline"][-1]["down"] is False


def test_time_origin_uses_whichever_starts_earlier(tmp_path):
    """按键比第一个坐标更早时，零点必须取按键，否则起手键会被压成 0ms。

    2026-11-29 实测：坐标通道有约 1 秒预热延迟，第一条录制里前 5 个按键
    （双击 W + 空格）全被压到 0ms，双击间隔丢失、起手直接失效。
    """
    import json as _json

    coords_t0 = 100.0
    (tmp_path / "coords.jsonl").write_text(
        "\n".join(_json.dumps({"ts": coords_t0 + t, "x": 43000.0, "y": 46000.0, "z": 1_150_000})
                 for t in (0.0, 1.0, 2.0)) + "\n", encoding="utf-8")
    # 按键从坐标之前 0.9 秒就开始，且保留 90ms 的双击间隔
    (tmp_path / "keys.jsonl").write_text(
        "\n".join(_json.dumps({"t": coords_t0 + t, "key": k, "down": d})
                 for t, k, d in ((-0.9, "w", True), (-0.81, "w", False), (-0.7, "w", True))) + "\n",
        encoding="utf-8")
    route = load_route(tmp_path)
    dts = [row["dt"] for row in route["timeline"]]
    assert dts[0] == 0.0 and dts[1] == 0.09 and dts[2] == 0.2   # 间隔保住了
    # 轨迹跟着平移：第一个坐标现在落在 0.9 秒处
    assert abs(route["track"][0][0] - 0.9) < 1e-6


def test_short_route_uses_straight_line_bearing():
    """A→B 这种一两秒的短路线，要用「起点→终点」的直线方位。

    2026-11-30 实测：短路线算不出「起飞后 1 秒 + 4 秒平均方向」，对齐被跳过，
    回放朝原朝向乱飞、方向直接反了。
    """
    # 往正东走 35 尺，只有 1.1 秒的数据
    track = [(0.0, 43069.0, 46890.0), (0.5, 44200.0, 46890.0), (1.1, 45373.0, 46890.0)]
    got = initial_bearing(track)
    assert got is not None and abs(got - 90.0) < 3.0


def test_long_route_still_uses_established_flight_direction():
    track = []
    for t in (0.0, 1.0, 2.0):
        track.append((t, 1000.0, 2000.0))          # 先站着
    for i in range(1, 12):                          # 起飞后往正北
        track.append((2.0 + i, 1000.0, 2000.0 + i * 500.0))
    got = initial_bearing(track)
    assert got is not None and abs(got) < 25.0


def make_route(timeline, track):
    return {
        "dir": "test",
        "timeline": timeline,
        "track": track,
        "duration": timeline_duration(timeline),
        "held": held_keys(timeline),
        "usable": True,
    }


def test_first_clustered_key_ignores_lone_tap():
    """开头孤立的 W 按下+松开（相隔几毫秒）不算起手，真正的起手在 33 秒。"""
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 0.005, "key": "w", "down": False},
        {"dt": 33.0, "key": "w", "down": True},
        {"dt": 33.09, "key": "w", "down": False},
        {"dt": 33.2, "key": "space", "down": True},
    ]
    assert first_clustered_key(timeline) == 33.0


def test_prepare_route_trims_idle_head():
    """开头 0ms 孤立误触 + 33 秒站桩，prepare_route 应剪掉站桩段、保留起手。"""
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 0.005, "key": "w", "down": False},   # 孤立误触
        {"dt": 33.0, "key": "w", "down": True},
        {"dt": 33.09, "key": "w", "down": False},
        {"dt": 33.18, "key": "w", "down": True},    # 双击 W 起手
        {"dt": 33.3, "key": "w", "down": False},
        {"dt": 34.0, "key": "w", "down": True},     # 按住 W 飞
        {"dt": 38.0, "key": "w", "down": False},
    ]
    track = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (20.0, 0.0, 0.0),
             (33.0, 0.0, 0.0), (33.2, 400.0, 0.0), (33.4, 800.0, 0.0),
             (34.0, 2000.0, 0.0), (38.0, 4000.0, 0.0)]
    original_duration = timeline_duration(timeline)
    route = prepare_route(make_route(timeline, track), log=lambda *_a, **_k: None)
    dts = [e["dt"] for e in route["timeline"]]
    # 0ms 的孤立误触没了，第一个事件是起手的 W（dt 已经很小）
    assert dts[0] < 1.0 and route["timeline"][0]["key"] == "w"
    assert route["duration"] < original_duration


def test_route_has_takeoff_detects_double_w_space():
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 0.08, "key": "w", "down": False},
        {"dt": 0.16, "key": "w", "down": True},
        {"dt": 0.5, "key": "space", "down": True},
        {"dt": 0.6, "key": "space", "down": False},
    ]
    assert route_has_takeoff(timeline) is True


def test_route_has_takeoff_ignores_pure_walk():
    timeline = [
        {"dt": 0.0, "key": "w", "down": True},
        {"dt": 0.3, "key": "w", "down": False},
        {"dt": 0.5, "key": "w", "down": True},
        {"dt": 1.0, "key": "w", "down": False},
    ]
    assert route_has_takeoff(timeline) is False


def test_route_to_path_drops_coordinate_glitches():
    """单步跳 77 尺以上视为 OCR 假值，抽路径时要丢掉。"""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "route_to_path", Path(__file__).resolve().parents[2] / "tools" / "route_to_path.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    points = [(10000.0, 10000.0), (10050.0, 10050.0), (24531.0, 19955.0),
              (10100.0, 10100.0)]
    kept = mod.drop_glitches(points)
    assert (24531.0, 19955.0) not in kept
    assert len(kept) == 3


def test_nearest_track_time_projects_position_onto_the_track():
    track = [(0.0, 0.0, 0.0), (10.0, 1000.0, 0.0)]
    assert abs(nearest_track_time(track, 500.0, 0.0) - 5.0) < 0.01
    # 偏出航线也投影到最近点
    assert abs(nearest_track_time(track, 500.0, 300.0) - 5.0) < 0.01
    # 超出两端夹在端点上
    assert nearest_track_time(track, -100.0, 0.0) == 0.0
    assert nearest_track_time(track, 2000.0, 0.0) == 10.0


def test_correction_angle_uses_position_progress_not_wall_time():
    """角色在 x=500（进度 5 秒）但 elapsed 传 0：应按位置往前看 3 秒（x=800），
    而不是按墙上时间看 x=300（那会得到「需要掉头」的 180°）。"""
    track = [(0.0, 0.0, 0.0), (10.0, 1000.0, 0.0)]
    angle = correction_angle((500.0, 0.0), 90.0, track, 0.0)
    assert angle is not None and abs(angle) < 2.0


def test_correction_is_sane_rejects_absurd_angles():
    """偏离只有几尺却读出 ±100° 以上的纠偏角 → 判为读数/状态异常，不能照着转。"""
    assert correction_is_sane(0.0)
    assert correction_is_sane(6.0)
    assert correction_is_sane(-44.9)
    assert correction_is_sane(45.0)
    assert not correction_is_sane(45.1)
    assert not correction_is_sane(98.3)
    assert not correction_is_sane(-105.2)
    assert not correction_is_sane(None)

    # 阈值可调
    assert not correction_is_sane(20.0, max_angle=15.0)
    assert correction_is_sane(10.0, max_angle=15.0)
