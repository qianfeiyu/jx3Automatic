"""路线回放：把录下来的「真实按键时间线」重放一遍。

为什么走这条路（2026-11-24 结论）：
  靠截图读段位再补按键，一次循环要两次 OCR（0.3~0.5 秒），而大轻功的节奏是
  双击 W 间隔 90 毫秒、纵跃间隔两三百毫秒——反应速度根本追不上，人只能在地上
  反复起跳。所以改成「录一次、放一次」：真人按键的时序由提权服务原子执行，
  客户端只负责起点校验和运行中的轨迹监督。

数据来源：tools/flight_record_task.py 录出来的 keys.jsonl / coords.jsonl
  keys.jsonl:   {"t": 1794497628.089, "key": "w", "down": true}
  coords.jsonl: {"x": 7485, "y": 6770, "z": 1191191, "ts": 1794497631.152}
"""

from __future__ import annotations

import json
import math
from pathlib import Path

# 回放/监督的默认参数
START_TOLERANCE_UNITS = 1300.0   # 起点校验：20 尺以内才算「站在同一起跑线」
DEVIATION_LIMIT_UNITS = 4000.0   # 运行中偏离录制轨迹超过 60 尺就中止
MAX_TIMELINE_SECONDS = 180.0     # 一条路线最长回放 3 分钟
MIN_EVENTS = 4                   # 少于这么多次按键的录制不当作路线


def load_events(path: Path | str) -> list[dict]:
    """读 keys.jsonl，按时间排序。"""
    rows: list[dict] = []
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        key = str(row.get("key", "")).strip()
        if not key or "t" not in row:
            continue
        rows.append({"t": float(row["t"]), "key": key, "down": bool(row.get("down", True))})
    rows.sort(key=lambda row: row["t"])
    return rows


def build_timeline(
    events: list[dict], *, base: float | None = None, max_seconds: float = MAX_TIMELINE_SECONDS
) -> list[dict]:
    """把绝对时间戳的按键事件转成相对时间线。

    base 是时间线的零点：**必须和轨迹用同一个零点**（录制开始时刻），
    否则「剪掉开头 N 秒」会把轨迹和按键剪错位（2026-11-25 踩过：
    轨迹从录制开始算、按键从第一个按键算，差 7 秒，结果把起手按键剪掉了）。
    不传时退回「第一个按键」为 0（旧行为，只适合不做剪切的场景）。
    """
    if not events:
        return []
    t0 = base if base is not None else events[0]["t"]
    timeline: list[dict] = []
    for row in events:
        dt = row["t"] - t0
        if dt > max_seconds:
            break
        timeline.append({"dt": round(max(0.0, dt), 3), "key": row["key"], "down": row["down"]})
    return timeline


def timeline_duration(timeline: list[dict]) -> float:
    return timeline[-1]["dt"] if timeline else 0.0


def held_keys(timeline: list[dict]) -> list[str]:
    """时间线跑完时仍然按着的键（回放结束必须补 key_up，否则角色会一直跑）。"""
    state: dict[str, bool] = {}
    for row in timeline:
        state[row["key"]] = row["down"]
    return [key for key, down in state.items() if down]


def load_track(path: Path | str) -> list[tuple[float, float, float]]:
    """读 coords.jsonl，返回 [(相对秒, x, y), ...]，首条为 0 秒。"""
    raw: list[tuple[float, float, float]] = []
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
            raw.append((float(row["ts"]), float(row["x"]), float(row["y"])))
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            continue
    raw.sort(key=lambda item: item[0])
    # 丢掉明显超出世界范围的读数（x/y 只有 5 位；6 位基本是地图编号粘位）
    raw = [item for item in raw if 1_000 <= item[1] <= 99_999 and 1_000 <= item[2] <= 99_999]
    if not raw:
        return []
    # 丢掉「不可能」的跳变：录制器把 OCR 原样写进文件，偶尔会把地图编号的 1 粘到 x 上
    # （76124 → 176124，一次偏 10 万单位）。按 6000 单位/秒 + 3000 余量做闸门。
    # 锚点不能直接取第一个点：它本身可能就是那个坏值（176124 vs 76124），
    # 之后所有正常点都会被它挡掉。用前几个点的中位数当锚。
    head = raw[: min(5, len(raw))]
    anchor_x = sorted(p[1] for p in head)[len(head) // 2]
    anchor_y = sorted(p[2] for p in head)[len(head) // 2]
    cleaned: list[tuple[float, float, float]] = []
    anchor_index = 0
    for index, row in enumerate(raw):
        if math.hypot(row[1] - anchor_x, row[2] - anchor_y) <= 6000.0:
            cleaned.append(row)
            anchor_index = index
            break
    if not cleaned:
        cleaned = [raw[0]]
    for t, x, y in raw[anchor_index + 1:]:
        pt, px, py = cleaned[-1]
        dt = max(0.05, min(3.0, t - pt))
        if math.hypot(x - px, y - py) > 3000.0 + 6000.0 * dt:
            continue
        cleaned.append((t, x, y))
    t0 = cleaned[0][0]
    return [(max(0.0, t - t0), x, y) for t, x, y in cleaned]


def expected_position(track: list[tuple[float, float, float]], seconds: float) -> tuple[float, float] | None:
    """按时间在录制轨迹里插值出「此刻应该在的位置」。"""
    if not track:
        return None
    if seconds <= track[0][0]:
        return track[0][1], track[0][2]
    if seconds >= track[-1][0]:
        return track[-1][1], track[-1][2]
    for index in range(1, len(track)):
        t0, x0, y0 = track[index - 1]
        t1, x1, y1 = track[index]
        if t0 <= seconds <= t1:
            span = t1 - t0
            ratio = 0.0 if span <= 0 else (seconds - t0) / span
            return x0 + (x1 - x0) * ratio, y0 + (y1 - y0) * ratio
    return track[-1][1], track[-1][2]


def distance(ax: float, ay: float, bx: float, by: float) -> float:
    return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5


def start_ok(current: tuple[float, float] | None, track: list[tuple[float, float, float]],
             tolerance: float = START_TOLERANCE_UNITS) -> tuple[bool, float | None]:
    """角色是不是站在录制起点附近。返回 (是否通过, 距离)。"""
    if current is None or not track:
        return False, None
    gap = distance(current[0], current[1], track[0][1], track[0][2])
    return gap <= tolerance, gap


def load_route(route_dir: Path | str) -> dict:
    """读一个录制目录，返回 {events, timeline, track, duration}。"""
    route = Path(route_dir)
    events = load_events(route / "keys.jsonl")
    # 轨迹的绝对零点 = 录制开始时刻；时间线要和它对齐
    # 零点要取「按键」和「坐标」里更早的那个：坐标通道有约 1 秒预热延迟，
    # 录制开始时按键往往比第一个坐标还早，只按坐标取零点会把起手几个键压成 0ms
    # （双击 W 的 90ms 间隔就没了，起手直接失效——2026-11-29 实测）。
    coords_t0: float | None = None
    try:
        for line in (route / "coords.jsonl").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.strip():
                coords_t0 = float(json.loads(line)["ts"])
                break
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        coords_t0 = None
    key_t0 = events[0]["t"] if events else None
    candidates = [t for t in (coords_t0, key_t0) if t is not None]
    base = min(candidates) if candidates else None
    timeline = build_timeline(events, base=base)
    track = load_track(route / "coords.jsonl")
    if base is not None and coords_t0 is not None:
        # 轨迹原本以「第一个坐标」为 0，现在要跟时间线共用更早的零点
        shift = coords_t0 - base
        if shift > 0:
            track = [(t + shift, x, y) for t, x, y in track]
    return {
        "dir": str(route),
        "events": events,
        "timeline": timeline,
        "track": track,
        "duration": timeline_duration(timeline),
        "held": held_keys(timeline),
        "usable": len(timeline) >= MIN_EVENTS and bool(track),
    }


def initial_bearing(
    track: list[tuple[float, float, float]], min_move: float = 200.0, settle_seconds: float = 4.0
) -> float | None:
    """录制路线的「起飞朝向」（罗盘方位：0=北，顺时针）。

    注意不能只看「第一次位移」：大轻功起手是纵跃，那一下的横向分量会把方位带偏。
    2026-11-25 实测：按首次位移算出来 244°，而 10s 后真实平飞方向是 225~233°，
    差 15~19°——主人一眼就看出「起飞偏了 15 度」。
    做法：起飞后等 1 秒，再取 settle_seconds 内的净位移方向。
    """
    if len(track) < 3:
        return None

    # 短路线兜底：录制太短（比如 A→B 只有 1.1 秒）时，「起飞后 1 秒 + 取 4 秒平均
    # 方向」根本取不到数据，于是对齐被跳过、回放朝原朝向乱飞（2026-11-30 实测方向
    # 直接反了）。这种情况直接用「起点 → 终点」的直线方位，短距离下它足够准。
    span_s = track[-1][0] - track[0][0]
    straight = distance(track[0][1], track[0][2], track[-1][1], track[-1][2])
    if span_s < settle_seconds + 2.5 or straight < 600.0:
        if straight < min_move:
            return None
        return bearing_between((track[0][1], track[0][2]), (track[-1][1], track[-1][2]))

    start = find_takeoff(track) or 0.0

    def pos_at(seconds: float) -> tuple[float, float] | None:
        if seconds <= track[0][0]:
            return track[0][1], track[0][2]
        for index in range(1, len(track)):
            t0, x0, y0 = track[index - 1]
            t1, x1, y1 = track[index]
            if t0 <= seconds <= t1:
                span = t1 - t0
                ratio = 0.0 if span <= 0 else (seconds - t0) / span
                return x0 + (x1 - x0) * ratio, y0 + (y1 - y0) * ratio
        return track[-1][1], track[-1][2]

    # 采样窗口必须完整落在轨迹里。find_takeoff 靠速度阈值判起飞，遇到「先慢速
    # 移动、后半程才加速」的路线会把起飞判到很晚（2026-12-06 实测：7.1 秒/12 秒），
    # 于是 start+1 ~ start+5 越过终点、采到的是降落减速段，方向完全反了
    # （算出 122.5°，真实该是 67.8°）。
    # 窗口放不下就退回「起点→终点」直线方位——短/直路线下它足够准。
    end_t = track[-1][0]
    straight_bearing = bearing_between((track[0][1], track[0][2]),
                                       (track[-1][1], track[-1][2]))
    p1 = pos_at(start + 1.0)
    p2 = pos_at(start + 1.0 + settle_seconds)
    if start + 1.0 + settle_seconds <= end_t and p1 is not None and p2 is not None:
        dx, dy = p2[0] - p1[0], p2[1] - p1[1]
        if math.hypot(dx, dy) >= min_move:
            got = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
            # 与直线方位差超过 45° 说明采样窗口大概率落在降落/减速段（轨迹点稀疏时
            # find_takeoff 会判晚），这种「稳定方向」不可信，退回直线方位。
            # 2026-12-06 实测：算出 122.5°，直线 67.8°，差 55°——飞反了方向。
            delta = abs((got - straight_bearing + 180.0) % 360.0 - 180.0)
            if delta <= 45.0:
                return got
            return straight_bearing

    # 兜底：起手就算不出「稳定平飞方向」（短促一跳、落地太快……），
    # 退而用「起点→终点」的直线方位——短距离下它够准，总比不对齐强。
    if straight < min_move:
        return None
    return bearing_between((track[0][1], track[0][2]), (track[-1][1], track[-1][2]))


def distance_to_path(x: float, y: float, track: list[tuple[float, float, float]]) -> float:
    """点到整条航线的最短距离（横向偏离）。

    为什么不用「同一时刻该在的位置」做监督：回放的速度总会差一点点，
    沿航线的滞后会被算成偏离（2026-11-25 实测：0.2° 对齐也报 65 尺偏航）。
    真正要防的是「飞到航线外面去」，所以比的是到折线的垂距。
    """
    if not track:
        return float("inf")
    best = float("inf")
    if len(track) == 1:
        return distance(x, y, track[0][1], track[0][2])
    for index in range(1, len(track)):
        _t0, x0, y0 = track[index - 1]
        _t1, x1, y1 = track[index]
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        if length_sq <= 1e-9:
            gap = distance(x, y, x0, y0)
        else:
            proj = ((x - x0) * dx + (y - y0) * dy) / length_sq
            proj = max(0.0, min(1.0, proj))
            gap = distance(x, y, x0 + proj * dx, y0 + proj * dy)
        if gap < best:
            best = gap
    return best


# ---- 自动剪切：从「真正起飞那一刻」开始 ----
TAKEOFF_SPEED_UNITS = 900.0   # 一帧间隔内超过这个速度才算「在动」（≈14 尺/秒）


def find_takeoff(track: list[tuple[float, float, float]], speed: float = TAKEOFF_SPEED_UNITS) -> float | None:
    """在轨迹里找「开始持续移动」的时刻（相对秒）。

    用途：录制时主人先站着不动、过一会儿才起飞，前面那段静止不该算进路线。
    做法：逐点算瞬时速度，连续两次超过阈值才算真的起飞（避免坐标抖动误判）。
    返回 None 表示整条轨迹基本没动。
    """
    if len(track) < 3:
        return None
    hits = 0
    for index in range(1, len(track)):
        t0, x0, y0 = track[index - 1]
        t1, x1, y1 = track[index]
        dt = t1 - t0
        if dt <= 0:
            continue
        now_speed = math.hypot(x1 - x0, y1 - y0) / dt
        if now_speed >= speed:
            hits += 1
            if hits >= 2:
                return max(0.0, t1 - 0.6)   # 往前留 0.6 秒，保住起手的按键
        else:
            hits = 0
    return None


def trim_route(route: dict, start_seconds: float) -> dict:
    """把路线剪到从 start_seconds 开始（时间线、轨迹一起平移）。"""
    if start_seconds <= 0:
        return route
    timeline = [dict(row, dt=round(max(0.0, row["dt"] - start_seconds), 3))
                for row in route["timeline"] if row["dt"] >= start_seconds]
    track = [(max(0.0, t - start_seconds), x, y) for t, x, y in route["track"] if t >= start_seconds]
    return dict(route, timeline=timeline, track=track, duration=timeline_duration(timeline),
                held=held_keys(timeline))


def first_clustered_key(timeline: list[dict]) -> float | None:
    """找「第一个成簇的按键」的时刻，忽略开头孤立的误触。

    录制开头常有 0ms 按了一下 W 就松（孤立一对），真正的起手在几十秒之后。
    用孤立按键当锚点会把站桩段全留下，回放时白白站着（2026-12-02 实测挡了 33 秒）。
    判定：这个事件和它后面第 2 个事件也在 2 秒内，才算「成簇」。
    """
    for index, row in enumerate(timeline):
        window = timeline[index + 1 : index + 4]
        if len(window) >= 2 and (window[1]["dt"] - row["dt"]) <= 2.0:
            return row["dt"]
    return timeline[0]["dt"] if timeline else None


def route_has_takeoff(timeline: list[dict]) -> bool:
    """时间线里有没有「双击 W + 空格」的大轻功起手。

    光看速度会漏掉「走 12 秒 + 末尾飞 3 秒」的混合路线：p90 速度被走路拉低，
    判成纯走路，于是跳过大轻功那段的起飞检测/监督。这里直接认起手按键模式：
    双击 W（250ms 内）后 1 秒内、按住 W 时按了空格。
    """
    for i in range(len(timeline) - 2):
        a, b, c = timeline[i], timeline[i + 1], timeline[i + 2]
        if not (a["key"] == "w" and a["down"]
                and b["key"] == "w" and not b["down"]
                and c["key"] == "w" and c["down"]):
            continue
        if c["dt"] - a["dt"] > 0.25:
            continue
        for j in range(i + 3, min(len(timeline), i + 15)):
            if timeline[j]["key"] == "space" and timeline[j]["down"]:
                if timeline[j]["dt"] - c["dt"] <= 1.0:
                    return True
                break
    return False


def prepare_route(
    route: dict,
    *,
    no_trim: bool = False,
    trim_tail_s: float = 5.0,
    extra_tail_s: float = 0.0,
    log=print,
) -> dict:
    """回放前的清洗管线：剔滑行空格 → 剪站桩开头 → 按到达剪尾 → 可选额外剪尾。

    原来这段是散在 tools/route_replay.py main() 里 60 多行、四段各带一句「某天
    实测」注释的逻辑。收进来成纯函数，行为不变，方便单测钉住每段。
    """
    # 1. 剔除「滑行中按空格」——回放时会触发大提升，2026-11-25 差点摔死
    if route["timeline"]:
        cleaned, dropped = sanitize_timeline(route["timeline"])
        if dropped:
            log(f"剔除 {dropped} 个「滑行中按空格」事件（回放时会触发大提升，危险）")
            route = dict(route, timeline=cleaned, held=held_keys(cleaned))

    if no_trim:
        return route

    # 2. 剪掉开头站桩段。剪切点取「开始移动」和「第一个成簇按键」里更早的那个
    takeoff_at = find_takeoff(route["track"])
    first_key = first_clustered_key(route["timeline"])
    candidates = [v for v in (takeoff_at, first_key) if v is not None]
    if candidates:
        cut = max(0.0, min(candidates) - 0.15)
        if cut > 0.5:
            before = route["duration"]
            route = trim_route(route, cut)
            log(f"自动剪掉开头 {cut:.1f} 秒（站着不动那段）：时长 {before:.1f} → {route['duration']:.1f} 秒")

    # 3. 优先按「到达终点」裁尾；算不出到达才退回固定裁剪。
    #    只信到达时刻，绝不再叠加固定裁剪——否则会把降落段剪掉（2026-11-26 实测）。
    arrived = arrival_time(route["track"])
    if arrived is not None:
        if route["duration"] - arrived > 0.3:
            before = route["duration"]
            route = trim_tail(route, route["duration"] - arrived - 1.0)
            log(f"按「到达终点」裁掉末尾 {before - route['duration']:.1f} 秒："
                f"时长 {before:.1f} → {route['duration']:.1f} 秒")
        else:
            log("到达即结束，末尾无需裁剪")
    elif trim_tail_s > 0 and route["duration"] > trim_tail_s + 5:
        cut_at = route["duration"] - trim_tail_s
        tail = [p for p in route["track"] if p[0] >= cut_at]
        still = True
        if len(tail) >= 2:
            span = max(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(tail, tail[1:]))
            still = span < 800.0
        if still:
            before = route["duration"]
            route = trim_tail(route, trim_tail_s)
            log(f"裁掉末尾 {trim_tail_s:.0f} 秒（落地后站着那段）：时长 {before:.1f} → {route['duration']:.1f} 秒")
        else:
            log(f"末尾 {trim_tail_s:.0f} 秒还在移动（可能在降落），不裁")

    # 4. 额外裁尾（落地后走过去那段，交给 goto_point 走）
    if extra_tail_s > 0 and route["duration"] > extra_tail_s + 3:
        before = route["duration"]
        route = trim_tail(route, extra_tail_s)
        log(f"再额外裁掉末尾 {extra_tail_s:.1f} 秒（落地后走过去那段）："
            f"时长 {before:.1f} → {route['duration']:.1f} 秒")

    return route


def bearing_between(from_xy: tuple[float, float], to_xy: tuple[float, float]) -> float:
    """两点之间的罗盘方位（0=北，顺时针）。"""
    dx = to_xy[0] - from_xy[0]
    dy = to_xy[1] - from_xy[1]
    return (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0


def aim_point(
    track: list[tuple[float, float, float]], elapsed: float, ahead_seconds: float = 3.0
) -> tuple[float, float] | None:
    """回放纠偏时「该朝哪个点飞」。

    取「当前时刻 + ahead_seconds」在录制航线上的位置：朝一个稍靠前的点飞，
    比朝「此刻应在的位置」飞更稳（后者在落后时会让你原地打转）。
    """
    if not track:
        return None
    return expected_position(track, elapsed + ahead_seconds)


def held_at(timeline: list[dict], seconds: float) -> set[str]:
    """时间线上「某一时刻正被按住」的键。

    纠偏要用它：主人录的路线里有几段是松开 W 滑行的，滑行时转向不会真正改朝向
    （要按一次空格重新进轻功才会调整），那种时刻纠偏会把后面的空格时机搞乱。
    """
    state: dict[str, bool] = {}
    for row in timeline:
        if row["dt"] > seconds:
            break
        state[row["key"]] = bool(row["down"])
    return {key for key, down in state.items() if down}


def sanitize_timeline(timeline: list[dict]) -> tuple[list[dict], int]:
    """剔除「W 没按住时按空格」的事件。

    为什么必须剔：录制里主人滑行后想重新进轻功会按一下空格，但回放时这一下
    会触发大提升/纵跃，角色直接窜出去再掉下来——2026-11-25 差点摔死就是这两下。
    返回 (清洗后的时间线, 剔掉的事件数)。
    """
    clean: list[dict] = []
    dropped = 0
    for row in timeline:
        if row["key"] == "space" and "w" not in held_at(clean, row["dt"]):
            dropped += 1
            continue
        clean.append(row)
    return clean, dropped


def nearest_track_time(
    track: list[tuple[float, float, float]], x: float, y: float
) -> float | None:
    """把当前位置投影到航线上，返回最近点对应的时间（即实际飞行进度）。

    为什么不用墙上时间（elapsed）当进度：回放的速度总会和录制差一点，飞行快慢、
    转弯时机都会让「按时间算的进度」和「实际位置」错开；纠偏要瞄的是「我前方
    3 秒的航线」，不是「录制里第 N 秒的位置」。
    """
    if not track:
        return None
    if len(track) == 1:
        return track[0][0]
    best_d = float("inf")
    best_t: float | None = None
    for index in range(1, len(track)):
        t0, x0, y0 = track[index - 1]
        t1, x1, y1 = track[index]
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        if length_sq <= 1e-9:
            proj = 0.0
        else:
            proj = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / length_sq))
        px, py = x0 + proj * dx, y0 + proj * dy
        gap = distance(x, y, px, py)
        if gap < best_d:
            best_d = gap
            best_t = t0 + proj * (t1 - t0)
    return best_t


def correction_angle(
    current_xy: tuple[float, float],
    heading: float,
    track: list[tuple[float, float, float]],
    elapsed: float,
    ahead_seconds: float = 3.0,
) -> float | None:
    """回放中需要转多少度（正=向右）。不需要或算不出时返回 None。

    朝「当前进度 + ahead_seconds」的航线点算方位，再和当前朝向比——
    朝前方的点飞不会因为落后而原地打转。
    """
    # 按实际位置算进度（而不是墙上时间）：快慢差异不会让瞄准点错位。
    progress = nearest_track_time(track, current_xy[0], current_xy[1])
    if progress is None:
        progress = elapsed
    aim = aim_point(track, progress, ahead_seconds)
    if aim is None:
        return None
    want = bearing_between(current_xy, aim)
    return (want - heading + 180.0) % 360.0 - 180.0


def trim_tail(route: dict, seconds: float) -> dict:
    """裁掉时间线末尾 N 秒。

    录制常常在落地后又站了一会儿（等提示音、看结果），那段对回放没意义，
    白等几秒。裁掉后回放会正好在落地前后结束。
    """
    if seconds <= 0:
        return route
    end = max(0.0, route["duration"] - seconds)
    timeline = [dict(row) for row in route["timeline"] if row["dt"] <= end]
    track = [point for point in route["track"] if point[0] <= end]
    # 裁完不能留下「还按着」的键：否则回放结束那一刻角色还在按 W 跑，
    # 而我们又会在收尾松键——中间那段动作就是不可控的（实测裁出过 'w' 未松）。
    leftover = held_keys(timeline)
    for key in sorted(leftover):
        timeline.append({"dt": round(min(end, timeline_duration(timeline) + 0.01), 3), "key": key, "down": False})
    return dict(route, timeline=timeline, track=track,
                duration=end, held=held_keys(timeline))


# 空中纠偏的按键时长：宁少不多
INJECT_RATE = 300.0      # 保守假设的转向速率（实测 200~450 度/秒）
INJECT_GAIN = 0.5        # 只纠正一半误差，剩下的下一拍再说（避免一次转飞）
INJECT_MIN_MS = 22
INJECT_MAX_MS = 80       # 单次最多 80ms（≈24°，再大就猛了）


def inject_hold(diff_deg: float, rate: float = INJECT_RATE, gain: float = INJECT_GAIN) -> int:
    """把「需要转多少度」换成一次注入的按键毫秒数。

    2026-11-26 主人反馈「空中纠偏一次性转太多」——原因是按 |diff|/350 全量补偿
    且连续注入没有间隔。现在只补偿一半、单次封顶 80ms。
    """
    want = abs(diff_deg) * gain
    ms = int(round(want / rate * 1000.0))
    return max(INJECT_MIN_MS, min(INJECT_MAX_MS, ms))


# 单次纠偏角的上限：起飞前朝向已经对齐，中途不可能真的差出 45° 以上
CORRECT_MAX_DEG = 45.0


def correction_is_sane(diff_deg: float | None, max_angle: float = CORRECT_MAX_DEG) -> bool:
    """纠偏角是否在可信范围内（超过 max_angle 当作读数/状态异常，跳过这次纠偏）。

    2026-12-26 仰天池去程：偏离只有 2 尺却读出 +98.3°，照着注入 80ms 后把航线
    拐出 42.9 尺；2026-12-29 喂龟回程又连续出现 ±105~167° 的注入，落点偏了
    1116 尺。能稳定读出这么大角度，多半是小地图箭头认错/角色状态异常，不是
    真的航向 —— 宁可这一次不纠，也不能把船拐歪。
    """
    return diff_deg is not None and abs(diff_deg) <= max_angle


def arrival_time(track: list[tuple[float, float, float]], tol: float = 200.0) -> float | None:
    """「到达终点」的时刻：最后一次进入终点附近之后就没再离开过的时间点。

    用途：录制常常在落地后又走几步、站一会儿，那些对回放没意义。
    比固定裁 N 秒可靠——每段的地面时间长度不一样。
    """
    if not track:
        return None
    ex, ey = track[-1][1], track[-1][2]
    # 从后往前找连续「在终点附近」的起点
    index = len(track) - 1
    while index > 0 and math.hypot(track[index - 1][1] - ex, track[index - 1][2] - ey) <= tol:
        index -= 1
    if math.hypot(track[index][1] - ex, track[index][2] - ey) > tol:
        return None
    return track[index][0]
