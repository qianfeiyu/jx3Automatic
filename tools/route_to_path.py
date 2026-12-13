"""把一条录制路线抽成「航点路径」，供 goto_point --path 跟随。

为什么需要：键盘回放对走路路线不可靠——转向大多是鼠标转视角完成的，
keys.jsonl 里只有 W/空格，回放会直着走不转弯（2026-12-06 实测：47.9 秒的
走路路线只有 2 条按键）。而 coords.jsonl 记录了完整的位置变化，抽成航点后
goto_point 逐点跟随，转向由「到下一个航点的方位差」自然处理，不依赖按键时机。

用法：
    python tools/route_to_path.py --route data/flights/route_xxx --name qiqi_to_snow
会写到 data/nav/paths/<name>.json，格式：
    {"name": ..., "source": ..., "waypoints": [[x, y], ...]}
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def drop_glitches(
    points: list[tuple[float, float]], jump_limit: float = 5000.0
) -> list[tuple[float, float]]:
    """丢掉坐标假值：单步位移超过 jump_limit 的点视为 OCR 假跳变。

    按下限给 5000 单位（≈77 尺/步）：正常走路每步几十单位、飞行满速每秒约 2500 单位，
    都不可能一步跳 77 尺。实测同一条走路录制里有 126/134 尺的假跳变，会把路径总长
    从 116 尺撑到 362 尺。
    """
    if not points:
        return []
    out = [points[0]]
    for x, y in points[1:]:
        if math.hypot(x - out[-1][0], y - out[-1][1]) > jump_limit:
            continue
        out.append((x, y))
    return out


def simplify(track: list[tuple[float, float, float]], min_step: float) -> list[tuple[float, float]]:
    """按最小步长抽稀：每隔 >= min_step 取一个点，最后补上终点。

    不按时间采样：飞行段快、走路段慢，按时间会走得密疏不均。
    """
    points = [(float(t[1]), float(t[2])) for t in track]
    if not points:
        return []
    out = [points[0]]
    for x, y in points[1:]:
        if math.hypot(x - out[-1][0], y - out[-1][1]) >= min_step:
            out.append((x, y))
    if math.hypot(points[-1][0] - out[-1][0], points[-1][1] - out[-1][1]) > 1.0:
        out.append(points[-1])
    return out


def interpolate(points: list[tuple[float, float]], step: float) -> list[tuple[float, float]]:
    """把相邻太远的点之间补上中间点。

    录制轨迹有时很稀疏（实测雪区回程 113 尺只抽到 11 个点、间距 10 尺），
    跟随者走到下一航点时要转很大角度、每轮都在对齐，反而比密航点慢得多。
    补到和正常步长同量级（<= step*1.5）后，跟随路径就顺了。
    """
    if len(points) < 2:
        return points
    out = [points[0]]
    for x, y in points[1:]:
        px, py = out[-1]
        d = math.hypot(x - px, y - py)
        if d > step * 1.5:
            n = int(d // step)
            for i in range(1, n + 1):
                r = i / (n + 1)
                out.append((px + (x - px) * r, py + (y - py) * r))
        out.append((x, y))
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--route", required=True, help="路线目录（含 coords.jsonl）")
    parser.add_argument("--name", required=True, help="保存的名字（data/nav/paths/<name>.json）")
    parser.add_argument("--step", type=float, default=300.0,
                        help="抽稀步长（坐标单位，300 ≈ 4.6 尺）")
    args = parser.parse_args()

    route = Path(args.route)
    if not route.is_absolute():
        route = ROOT / route
    coords_file = route / "coords.jsonl"
    if not coords_file.exists():
        print(f"没找到 {coords_file}")
        return 1

    rows = []
    for line in coords_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
            rows.append((float(row["ts"]), float(row["x"]), float(row["y"])))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            continue
    rows.sort(key=lambda r: r[0])
    if len(rows) < 3:
        print(f"坐标点太少（{len(rows)}），抽不出路径")
        return 1

    # 从 keys.jsonl 里找「空格按下」的时刻，映射到最近的航点 —— 那就是要跳的台阶。
    # 主人录制时该跳的地方会按空格，等于天然标注了跳跃点（实测雪区回程两个空格，
    # 一个正好落在卡住的小台阶上）。
    jump_positions: list[tuple[float, float]] = []
    keys_file = route / "keys.jsonl"
    if keys_file.exists():
        keys = []
        for line in keys_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                k = json.loads(line)
            except json.JSONDecodeError:
                continue
            if str(k.get("key")) == "space" and k.get("down"):
                keys.append(float(k.get("t", 0.0)))
        for t in keys:
            if not rows:
                break
            near = min(rows, key=lambda r: abs(r[0] - t))
            jump_positions.append((near[1], near[2]))

    cleaned = drop_glitches([(float(r[1]), float(r[2])) for r in rows])
    waypoints = simplify([(0.0, x, y) for x, y in cleaned], args.step)
    out_dir = ROOT / "data" / "nav" / "paths"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{args.name}.json"
    jumps: list[int] = []
    for jx, jy in jump_positions:
        idx = min(range(len(waypoints)),
                  key=lambda i: math.hypot(waypoints[i][0] - jx, waypoints[i][1] - jy))
        d = math.hypot(waypoints[idx][0] - jx, waypoints[idx][1] - jy)
        if d <= 400.0 and idx not in jumps:      # 只在离航点够近时才算（≈6 尺）
            jumps.append(idx)

    payload = {
        "name": args.name,
        "source": str(route.relative_to(ROOT)) if route.is_relative_to(ROOT) else str(route),
        "start": [round(waypoints[0][0], 1), round(waypoints[0][1], 1)],
        "end": [round(waypoints[-1][0], 1), round(waypoints[-1][1], 1)],
        "waypoints": [[round(x, 1), round(y, 1)] for x, y in waypoints],
        "jumps": jumps,
    }
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")


    total = sum(
        math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(waypoints, waypoints[1:])
    )
    print(f"抽了 {len(waypoints)} 个航点（步长 {args.step:.0f}），总长 {total / 65:.0f} 尺")
    print(f"起点 ({waypoints[0][0]:.0f},{waypoints[0][1]:.0f}) → 终点 ({waypoints[-1][0]:.0f},{waypoints[-1][1]:.0f})")
    print(f"已保存：{out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
