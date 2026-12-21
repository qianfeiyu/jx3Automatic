"""角色坐标读取（官方 Lua 插件通道）。

设计文档：docs/superpowers/specs/2026-11-05-flight-learning-design.md §6.1
"""

from __future__ import annotations

import math
import json
import re
import time
from pathlib import Path
from typing import NamedTuple

_NUM = re.compile(r"-?\d+(?:\.\d+)?")


class Coord(NamedTuple):
    x: float
    y: float
    z: float
    ts: float


_MAP_PREFIX = re.compile(r"^\s*\[\s*\d+\s*\]")


def parse_coord_line(text: str) -> Coord | None:
    """从一行文本里取前三个数字当 x,y,z。

    注意 [7]17626,... 里的 [7] 是地图编号，不是 x！不剥掉会把 x 解析成 7
    （2026-12-05 实测，纯阳宫某处 y 是 4 位数时暴露）。
    """
    nums = _NUM.findall(_MAP_PREFIX.sub("", text or ""))
    if len(nums) < 3:
        return None
    try:
        x, y, z = (float(n) for n in nums[:3])
    except ValueError:
        return None
    return Coord(x, y, z, time.time())


def read_coords_file(path: Path) -> Coord | None:
    """读插件写出的坐标文件（取最后一行能解析的）。"""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except (FileNotFoundError, OSError):
        return None
    for line in reversed(text.strip().splitlines()):
        coord = parse_coord_line(line)
        if coord is not None:
            return coord
    return None


class CoordLogger:
    """按需把坐标追加成 JSONL（采集器每 100ms 调一次 run_once）。"""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path is not None else None
        self._fh = None

    def start(self, path: Path) -> None:
        self.stop()
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._fh = self.path.open("a", encoding="utf-8", newline="\n")

    def stop(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None

    def run_once(self, frame=None) -> "Coord | None":
        # frame 必须传：坐标的第三通道是「截屏读界面文字」，没有画面就只能返回 None
        coord = read_coords(frame)
        if coord is None or self.path is None:
            return None
        import json

        row = {"x": coord.x, "y": coord.y, "z": coord.z, "ts": coord.ts}
        line = json.dumps(row, ensure_ascii=False) + "\n"
        if self._fh is not None:
            self._fh.write(line)
            self._fh.flush()
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line)
        return coord


_FLIGHT_CFG: dict | None = None

# 屏幕 OCR 偶尔会「少一位」或「把后面的数字拼上来」，高度差 0.1 秒内不可能跳这么多
MAX_Z_JUMP = 200_000      # 200 米（原始单位是毫米）
MAX_XY_JUMP = 5_000       # 水平 5000 尺
MAX_Z_ABS = 8_000_000     # 8000 米，超过必然是读错


def filter_jumps(rows: list[dict]) -> list[dict]:
    """丢掉 x/y 或 z 跳变过大的坐标行（读错的那几条），其余保留原样。"""
    cleaned: list[dict] = []
    last = None
    for row in rows:
        try:
            x, y, z = float(row["x"]), float(row["y"]), float(row["z"])
        except (KeyError, TypeError, ValueError):
            continue
        if abs(z) > MAX_Z_ABS:
            continue
        if last is not None:
            lx, ly, lz = last
            if abs(z - lz) > MAX_Z_JUMP or abs(x - lx) > MAX_XY_JUMP or abs(y - ly) > MAX_XY_JUMP:
                continue
        last = (x, y, z)
        cleaned.append(row)
    return cleaned


def parse_coord_tolerant(text: str, hint: "Coord | None" = None) -> Coord | None:
    """容错解析：OCR 有时认不出逗号，会出现「24700 124761159104」这种粘连。

    格式固定是 X,Y,Z（Z 7 位），逗号丢了就不知道从哪切。
    所以给上一帧的坐标当参照：在所有合法切法里，挑「跟上一帧最接近」的那个
    ——高度和位置都不会在一帧内跳几百米，这个约束很硬。
    """
    if not text:
        return None

    # 优先按逗号切：文本里本来就有分隔符时，直接切最准。
    # 之前的做法是拿整串数字去搜索所有切法、按「离上一帧近」打分，结果
    # [7]17626,9146,1159680 被切成 (71762, 69146)——同分时取到了错的那个。
    parts = re.findall(r"\d+", _MAP_PREFIX.sub("", text))
    if len(parts) >= 3:
        # OCR 有时把「[7]」认成「7」粘在 x 前面（717637 而不是 17637），
        # 所以前两位各试去掉 0~2 个开头数字，再按范围 + 连续性挑最像的。
        best: tuple[float, int, int, int] | None = None
        raw_x, raw_y, raw_z = parts[0], parts[1], parts[2]
        # 只在「位数明显偏多」时才尝试裁掉开头（粘连的地图编号/UI 字符）。
        # 正常 x/y 是 4~5 位；如果无脑裁，会把 12491 这种正确值裁成 2491，
        # 而当 hint 本身已经被污染（1249）时，被裁的值离 hint 更近、反而得分更高，
        # 于是「纠错」把正确值纠成了错的（2026-12-06 实测：连读 1249/2491 来回跳）。
        trim_xs = (0, 1, 2) if len(raw_x) >= 6 else (0,)
        trim_ys = (0, 1) if len(raw_y) >= 6 else (0,)
        for trim_x in trim_xs:
            for trim_y in trim_ys:
                if len(raw_x) <= trim_x or len(raw_y) <= trim_y:
                    continue
                try:
                    x = int(raw_x[trim_x:])
                    y = int(raw_y[trim_y:])
                    z = int(raw_z)
                except ValueError:
                    continue
                if not (1_000 <= x <= 200_000 and 1_000 <= y <= 200_000 and 100_000 <= z <= 4_000_000):
                    continue
                if hint is not None:
                    if abs(z - hint.z) > 100_000 or abs(x - hint.x) > 20_000 or abs(y - hint.y) > 20_000:
                        continue
                    score = abs(z - hint.z) + abs(x - hint.x) * 10 + abs(y - hint.y) * 10
                else:
                    # 没有参照时：x 通常是 5 位、y 4~5 位，z 必须 7 位；少裁剪优先
                    score = abs(len(raw_x[trim_x:]) - 5) * 1_000 + abs(len(raw_y[trim_y:]) - 5) * 500 + trim_x * 10 + trim_y * 10
                if best is None or score < best[0]:
                    best = (score, x, y, z)
        if best is not None:
            return Coord(best[1], best[2], best[3], time.time())

    digits = "".join(re.findall(r"\d+", _MAP_PREFIX.sub("", text)))
    if len(digits) < 15:
        return None

    def plausible(x: int, y: int, z: int) -> bool:
        return (
            1_000 <= x <= 200_000
            and 1_000 <= y <= 200_000
            and 100_000 <= z <= 4_000_000
        )

    candidates: list[tuple[float, int, int, int]] = []
    # 左边可能粘着地图编号和相邻 UI 的文字，右边可能粘着「尺/秒」之类的数字，
    # 所以两头各试跳 0~3 位再切
    for skip_lead in (0, 1, 2, 3):
        for skip_tail in (0, 1, 2, 3):
            body = digits[skip_lead : len(digits) - skip_tail] if skip_tail else digits[skip_lead:]
            total = len(body)
            for z_len in (7, 8):
                for y_len in (4, 5, 6):
                    x_len = total - z_len - y_len
                    if x_len not in (4, 5, 6):
                        continue
                    x = int(body[:x_len])
                    y = int(body[x_len : x_len + y_len])
                    z = int(body[x_len + y_len :])
                    if not plausible(x, y, z):
                        continue
                    if hint is None:
                        score = abs(z - 1_150_000)  # 没有参照时，优先落在常见海拔附近
                    else:
                        # 用参照做硬性约束：一帧内高度不会跳 100 米、水平不会跳 2 万
                        if abs(z - hint.z) > 100_000 or abs(x - hint.x) > 20_000 or abs(y - hint.y) > 20_000:
                            continue
                        score = abs(z - hint.z) + abs(x - hint.x) * 10 + abs(y - hint.y) * 10
                    candidates.append((score, x, y, z))

    if not candidates:
        return None
    _score, x, y, z = min(candidates, key=lambda c: c[0])
    return Coord(x, y, z, time.time())


def _flight_cfg() -> dict:
    """配置只解析一次：每帧都读 YAML 要多花 70~80ms。"""
    global _FLIGHT_CFG
    if _FLIGHT_CFG is None:
        try:
            from jx3auto.core.config import load_config
            from jx3auto.core.run import project_root

            _FLIGHT_CFG = load_config(project_root() / "config.yaml").get("flight", {}) or {}
        except Exception:
            _FLIGHT_CFG = {}
    return _FLIGHT_CFG


def reset_coord_reader() -> None:
    """丢掉屏幕识别器锁定的框，强制下次重新检测（锁错框时用）。"""
    global _SCREEN_READER
    if _SCREEN_READER is not None and hasattr(_SCREEN_READER, "reset"):
        _SCREEN_READER.reset()


def read_coords(frame=None) -> Coord | None:
    """按优先级读坐标：插件文件 → 插件日志 → 屏幕上「当前位置」文字。"""
    cfg = _flight_cfg()
    for key in ("coord_file", "coord_log"):
        raw = cfg.get(key)
        if not raw:
            continue
        coord = read_coords_file(Path(raw))
        if coord is not None:
            return coord
    return _read_coords_screen(frame)


_SCREEN_READER = None


def _read_coords_screen(frame):
    """第三通道：截屏读界面上的「当前位置」坐标（茗伊信息显示）。"""
    global _SCREEN_READER
    if frame is None:
        return None
    if _SCREEN_READER is None:
        from jx3auto.features.flight.coord_screen import reader_from_config

        _SCREEN_READER = reader_from_config(_flight_cfg()) or False
    reader = _SCREEN_READER
    if not reader:
        return None
    # 上一帧坐标落盘：命令行工具每次都是新进程，内存里的 _last 永远是 None，
    # 连续性检查形同虚设——OCR 把地图编号粘进 x（14453→71453，差 700 尺）也能通过
    # （2026-12-05 实测：站在抄碑文点却被读成 719 尺外的山上）。
    if getattr(reader, "_last", None) is None:
        reader._last = _load_last_coord()
        # 从文件恢复 _last 时也要恢复「位数基准」：否则新进程的 _last_digits=0，
        # 截断守卫（位数变少）整条失效——15391 被 OCR 吞掉一位成 1539 会被接受，
        # 并写回 last_coord.json，坏值就一直循环（2026-12-21 实测）。
        if getattr(reader, "_last", None) is not None and hasattr(reader, "_last_digits"):
            reader._last_digits = sum(
                len(str(int(v))) for v in (reader._last.x, reader._last.y, reader._last.z)
            )
    try:
        coord = reader.read(frame)
    except Exception:  # noqa: BLE001 - 认字失败不该打断录制
        return None
    if coord is not None:
        _save_last_coord(coord)
    return coord


_LAST_COORD_PATH = Path("debug/last_coord.json")


def _load_last_coord() -> "Coord | None":
    try:
        data = _LAST_COORD_PATH.read_text(encoding="utf-8")
        raw = json.loads(data)
        ts = float(raw.get("ts", 0))
        if time.time() - ts > 900:      # 超过 15 分钟就别拿来当参照了（可能已经飞走了）
            return None
        return Coord(float(raw["x"]), float(raw["y"]), float(raw["z"]), ts)
    except Exception:  # noqa: BLE001
        return None


def _save_last_coord(coord: "Coord") -> None:
    try:
        _LAST_COORD_PATH.parent.mkdir(parents=True, exist_ok=True)
        _LAST_COORD_PATH.write_text(
            json.dumps({"x": coord.x, "y": coord.y, "z": coord.z, "ts": coord.ts}),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass





def read_coords_robust(frame_fn, samples: int = 4, need: int = 2, gap: float = 0.03):
    """多次采样取众数，得到可信坐标。

    为什么要这样：单次读数会被漏位/转置污染（1159360→159360 或 1193609），
    而一旦坏值被接受，连续性检查会把后面的好值全否掉（级联失效）。
    多次采样取众数可以绕开这个死结，代价约 100~150ms。
    """
    import time as _time
    from collections import Counter

    values = []
    for _ in range(samples):
        got = read_coords(frame_fn())
        if got is not None:
            values.append((round(got.x), round(got.y), round(got.z)))
        _time.sleep(gap)
    if not values:
        return None
    counted = Counter(values)
    best, count = counted.most_common(1)[0]
    if count < need:
        return None
    return Coord(float(best[0]), float(best[1]), float(best[2]), _time.time())


class CoordTracker:
    """取最新读数，并按「速度上限」剔掉离谱跳变。

    2026-11-22 教训：原来这里用「最近 5 次取众数」，只在站着不动时成立——
    飞行中每次读数都是新坐标，众数永远只有 1 次，于是 latest() 一直返回 None，
    飞行循环被误判成「读不到坐标」，白白放弃飞行甚至瞎飞。
    现在改成：认最新值，但要求位移不超过 速度上限 × 时间间隔 + 余量；
    超了就沿用上一个可信坐标（并且不把它算成「读不到」）。
    """

    def __init__(self, max_speed: float = 4000.0, margin: float = 400.0, stale_after: int = 2) -> None:
        # 4000 单位/秒 ≈ 61 尺/秒：实测轻功 1250 单位/秒，留足余量给坠落/冲刺
        self.max_speed = max_speed
        self.margin = margin
        # 连续这么多次读不到，就承认「现在没有可信坐标」，别再拿旧值骗调用方
        self.stale_after = stale_after
        self._misses = 0
        self._last: Coord | None = None

    def feed(self, frame_fn) -> "Coord | None":
        got = read_coords(frame_fn())
        if got is None:
            self._misses += 1
            if self._misses >= self.stale_after:
                return None
            return self._last
        if self._last is not None:
            dt = max(0.0, min(3.0, got.ts - self._last.ts))
            allowed = self.margin + self.max_speed * dt
            if math.hypot(got.x - self._last.x, got.y - self._last.y) > allowed:
                return self._last
        self._last = got
        self._misses = 0
        return got

    def latest(self) -> "Coord | None":
        return self._last

    def reset(self) -> None:
        self._last = None
        self._misses = 0
