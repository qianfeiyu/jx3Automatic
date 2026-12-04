"""走到目标点（按坐标 + 小地图朝向闭环），到了按 F 交互。

参数来源（2026-11-20 实测）：
  步行速度   313 坐标单位/秒   （1.0 秒走 302~324 单位）
  1 尺       ≈ 63 坐标单位     （步行也是 5 尺/秒）
  交互范围   ≈ 3 尺 ≈ 190 单位

每轮：读坐标（众数采样）→ 算方位和距离 → 偏差大就先转 → 否则按距离走一段。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.align import align_bearing  # noqa: E402
from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.nav.astar import path_world  # noqa: E402
from jx3auto.features.nav.grid import GridMap  # noqa: E402
from jx3auto.features.nav.plan import block_point_ahead, next_waypoint  # noqa: E402
from jx3auto.features.flight.coords import read_coords_robust  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for  # noqa: E402
from jx3auto.features.flight.targets import load as load_targets  # noqa: E402

UNITS_PER_SECOND = 313.0   # 步行速度（实测 302~324）
UNITS_PER_CHI = 65.0       # 1 尺 ≈ 65 坐标单位（两点交叉验证：409/6.3=64.9、1364/21=65.0）
STOP_UNITS = 190.0         # 约 3 尺，进交互范围（实测 2.2~2.7 尺按 F 有效，3.5 尺无效）
TURN_THRESHOLD = 15.0      # 偏差超过这个角度就先转
MAX_WALK = 1.2             # 单次最多走这么久，避免冲过头
CLIFF_DROP = 5000.0        # 一步之内掉这么多单位（≈77 尺）就当悬崖，标记禁行
CLOSE_UNITS = 600.0        # 6 尺以内：不精调朝向，直接走
ACCEPT_UNITS = 200.0       # 回合用尽时，3 尺以内才算到位（实测 3.5 尺按 F 无效）

NAV_MEMORY = ROOT / "data" / "nav" / "learned.json"   # 撞过的墙记在这儿，下次直接用


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, help="目标点名字（来自 data/quest_targets.json）")
    parser.add_argument("--stop-units", type=float, default=STOP_UNITS)
    parser.add_argument("--rounds", type=int, default=14)
    parser.add_argument("--key", default="f", help="到达后按的交互键")
    parser.add_argument("--no-interact", action="store_true")
    parser.add_argument("--via", default="", help="直走不通时先绕的中间点名（例如墙上缺口）")
    parser.add_argument("--fresh", action="store_true", help="忽略已学到的墙，从空地图开始")
    parser.add_argument("--jump-gap", type=int, default=220,
                        help="二段跳两下空格的间隔（毫秒，默认 220）")
    args = parser.parse_args()

    target = load_targets().get("targets", {}).get(args.target)
    if not target:
        print("目标点表里没有:", args.target)
        return 1
    compass = json.loads((ROOT / "models" / "compass.json").read_text(encoding="utf-8"))
    world_to_compass = float(compass["offset"])
    arrow_to_compass = float(compass["arrow_offset"])

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    heading_reader = MinimapHeading()

    def grab():
        return grab_window(info)

    def coords():
        return read_coords_robust(grab)

    def heading():
        """读 3 次取中位：走路时偶尔会读到脏值（静止时是稳定的）。"""
        values = []
        for _ in range(3):
            got = heading_reader.angle(grab(), max_jump=180.0)
            if got is not None:
                values.append(got)
            time.sleep(0.04)
        if not values:
            return None
        values.sort()
        return (values[len(values) // 2] + arrow_to_compass) % 360.0

    tx, ty = float(target["x"]), float(target["y"])
    from jx3auto.features.death import is_downed

    def load_grid() -> GridMap:
        """读上次学到的墙；没有就从空图开始。"""
        if args.fresh or not NAV_MEMORY.exists():
            return GridMap()
        try:
            data = json.loads(NAV_MEMORY.read_text(encoding="utf-8"))
            grid = GridMap.from_dict(data)
            known = len(grid.blocked) + len(grid.hazard)
            if known:
                print(f"  载入记忆：已知 {len(grid.blocked)} 格墙、{len(grid.hazard)} 格危险区")
            return grid
        except (OSError, json.JSONDecodeError, TypeError) as error:
            print(f"  记忆文件读不了（忽略）：{error}")
            return GridMap()

    def save_grid(grid: GridMap) -> None:
        """把这次撞出来的墙存下来——「撞一次记一辈子」就在这里。"""
        if not (grid.blocked or grid.hazard):
            return
        try:
            NAV_MEMORY.parent.mkdir(parents=True, exist_ok=True)
            NAV_MEMORY.write_text(
                json.dumps(grid.to_dict(), ensure_ascii=False), encoding="utf-8"
            )
        except OSError as error:
            print(f"  记忆存不下来（忽略）：{error}")

    def do_jump(double: bool = False) -> None:
        """按住 W + 空格跳；double=True 时空中再补一下空格（二段跳，能过更高的石头）。

        走服务端的原子动作：两下空格的间隔在客户端分开发会被抖动毁掉。
        """
        keys.jump(double=double, gap_ms=args.jump_gap)

    def walk_to(goal_x: float, goal_y: float, rounds: int, stop_units: float,
                label: str, interact: bool = True) -> int:
        """规划式行走：网格 A* 选航点，撞住就把「前方那一格」标成墙再重规划。

        为什么不再「朝目标直线冲」：剑三里墙、箱子、台阶到处是，直线必然卡住，
        而且卡住之后只能瞎绕（后退、侧移）。有了坐标就能建局部地图——撞一次记一次，
        下次直接绕开，越走越熟。
        """
        grid = load_grid()
        escaped = 0
        best_dh = float("inf")     # 历史最近距离
        stall = 0                  # 连续多少轮没更近
        wander = 0                 # 连续多少轮「在动但没靠近」
        blocked_count = 0
        round_index = 0
        attempts = 0
        max_attempts = rounds * 5
        print(f"「{label}」按网格规划走（{grid.cell_units / UNITS_PER_CHI:.0f} 尺一格）")

        while round_index < rounds and attempts < max_attempts:
            attempts += 1
            # 倒地时坐标照样能读，但按什么都不动，必须先拦掉
            if is_downed(grab()):
                print("角色倒地（重伤），先原地疗伤再来")
                return 4
            here = coords()
            if here is None:
                print(f"  读不到坐标，重试（第 {attempts} 次采样）")
                time.sleep(0.1)
                continue
            round_index += 1
            dh = math.hypot(goal_x - here.x, goal_y - here.y)
            # 「卡住」的判据是**距离没变近**，不是「没位移」：
            # 顶在墙上时角色会因为贴墙滑动而一直“在动”，实测原地磨了 14 轮都没报卡住。
            if dh < best_dh - 50:
                best_dh = dh
                stall = 0
            else:
                stall += 1
            if dh <= stop_units:
                print("已进入交互范围")
                if interact and not args.no_interact:
                    keys.press(args.key, hold_ms=60)
                    print(f"已按 {args.key}")
                return 0

            path = path_world(grid, (here.x, here.y), (goal_x, goal_y))
            if path is None:
                print(f"  已知区域内走不通（已标 {blocked_count} 格墙）")
                return 3
            # 目标格本身被标成墙时，A* 会把终点换到旁边最近的可走格。
            # 那种情况下永远进不了 stop_units，所以放宽到「一格之内」算到位。
            goal_cell = grid.to_cell(goal_x, goal_y)
            end_cell = grid.to_cell(path[-1][0], path[-1][1])
            reachable_stop = stop_units if end_cell == goal_cell else max(stop_units, grid.cell_units * 1.2)
            if dh <= reachable_stop:
                print("已进入交互范围" + ("" if end_cell == goal_cell else "（目标点被墙占，走到旁边最近处）"))
                if interact and not args.no_interact:
                    keys.press(args.key, hold_ms=60)
                    print(f"已按 {args.key}")
                return 0
            waypoint = next_waypoint(path, (here.x, here.y), grid.cell_units * 0.5)
            if waypoint is None:
                print("  规划结果为空")
                return 3

            dx, dy = waypoint[0] - here.x, waypoint[1] - here.y
            step_len = math.hypot(dx, dy)
            bearing = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
            now_heading = heading()
            diff = None if now_heading is None else normalize(bearing - now_heading)
            diff_txt = "?" if diff is None else f"{diff:+.0f}"
            print(
                f"  第 {round_index} 轮：距目标 {dh / UNITS_PER_CHI:.1f} 尺"
                f"｜航点 ({waypoint[0]:.0f},{waypoint[1]:.0f})｜差 {diff_txt}"
            )

            # 已经很近（6 尺内）就不再做精确转向：罗盘本身有 ±10° 量化抖动，
            # 在这个距离上「转正」的收益远小于浪费的回合——会变成原地反复找方向
            # （2026-12-04 实机：停在柒柒旁边转了 20 多轮、看日志一串 [ ] 按键）。
            if diff is not None and abs(diff) > TURN_THRESHOLD and dh > CLOSE_UNITS:
                # 闭环小步转：开环按毫秒算会转过头（实测同一条命令能差 ±50%）
                align_bearing(bearing, heading, keys, tol=TURN_THRESHOLD, rounds=3)
                continue

            walk = min(MAX_WALK, max(0.15, step_len / UNITS_PER_SECOND))
            keys.key_down("w")
            time.sleep(walk)
            keys.key_up("w")
            time.sleep(0.25)

            after = coords()
            if after is None:
                continue
            moved = math.hypot(after.x - here.x, after.y - here.y)
            # 注意：只有「真没动」才算撞墙去标图。
            # 「在动但没靠近」（绕路、朝向偏）绝不能标墙——上一版把这种情况也标了，
            # 结果在若兰旁边凭空标出两格假墙（2026-11-30 实测），地图越跑越假。
            if stall >= 2 and moved >= 12:
                wander += 1
                print(f"     没靠近但在动（{wander}/3，可能在绕路或朝向偏），重新规划")
                if wander < 3:
                    stall = 0
                    continue
                # 反复「横着走但前进不了」＝前面多半有东西挡着（栏杆、台阶边），
                # 不能一直绕圈：按撞住处理，标墙 + 脱困（2026-12-02 实测卡在 67 尺来回转）
                wander = 0
                print("     连续三轮没靠近 → 按撞住处理")
                moved = 0.0
            if stall >= 2:
                moved = 0.0
            # 悬崖检测：一步之内掉太多，说明刚才那一步是在往下跳崖
            if after.z < here.z - CLIFF_DROP:
                drop = here.z - after.z
                cell = grid.mark_hazard(after.x, after.y)
                save_grid(grid)
                print(f"     ⚠ 脚下掉了 {drop:.0f} 单位（≈{drop / UNITS_PER_CHI:.0f} 尺）→ 标记危险格 {cell}，退回来")
                keys.key_down("s")
                time.sleep(0.7)
                keys.key_up("s")
                continue
            if moved >= 12:
                wander = 0
                continue

            # 撞住了：障碍在正前方，把那一格标成墙，下一轮 A* 会自己绕
            cell = block_point_ahead(grid, (here.x, here.y), waypoint)
            save_grid(grid)      # 学到就存，别等走完（中途放弃也不该白撞）
            blocked_count += 1
            escaped += 1
            print(f"     撞住了（位移 {moved:.0f}）→ 标记墙 {cell}（累计 {blocked_count} 格）")
            # 标墙之外仍然试一下物理手段：低矮杂物跳一下就过去了，不值得当墙
            # 脱困顺序（主人 2026-12-04 指点的关键一条：**贴着墙时先退再转**，
            # 顺着墙往左右挪是挪不动的）：
            #   后退 + 左转走一段 → 跳 → 后退 + 右转走一段 → 掉头
            phase = escaped % 4
            if phase == 1:
                print("     后退一步 → 左转再走")
                keys.key_down("s")
                time.sleep(0.6)
                keys.key_up("s")
                time.sleep(0.2)
                keys.turn_key(turn_key_for(-50), deg_to_ms(50))
                time.sleep(0.2)
                keys.key_down("w")
                time.sleep(1.0)
                keys.key_up("w")
            elif phase == 2:
                print("     试跳跃 / 二段跳（低矮障碍）")
                do_jump(double=(escaped > 4))
            elif phase == 3:
                print("     后退一步 → 右转再走")
                keys.key_down("s")
                time.sleep(0.6)
                keys.key_up("s")
                time.sleep(0.2)
                keys.turn_key(turn_key_for(50), deg_to_ms(50))
                time.sleep(0.2)
                keys.key_down("w")
                time.sleep(1.0)
                keys.key_up("w")
            else:
                print("     掉头 180 度重试（怀疑朝向读反了）")
                keys.turn_key(turn_key_for(180), deg_to_ms(180))
                time.sleep(0.4)
                keys.key_down("w")
                time.sleep(0.9)
                keys.key_up("w")
            time.sleep(0.3)
            if blocked_count > 80:
                print("  标记的墙太多，地形可能过于复杂，先停下")
                return 3

        # 轮次用尽但已经快到了（比如差 2 尺、就差最后一步），按到达算——
        # 再多跑一轮也只是白等（2026-12-02 实测卡在 2.4 尺、只差一个回合）。
        if best_dh <= max(stop_units * 1.6, grid.cell_units, ACCEPT_UNITS):
            print(f"「{label}」轮次用尽但最近已到 {best_dh / UNITS_PER_CHI:.1f} 尺，按到达处理")
            if interact and not args.no_interact:
                keys.press(args.key, hold_ms=60)
                print(f"已按 {args.key}")
            return 0
        print(f"「{label}」轮次用尽，可能还没到（最近 {best_dh / UNITS_PER_CHI:.1f} 尺）")
        return 3

    print(f"目标「{args.target}」({tx:.0f}, {ty:.0f})，进 {args.stop_units:.0f} 单位内按 {args.key}")

    # walk_to 内部会自己把学到的墙存盘（见 save_grid 调用点），这里只负责收尾
    code = walk_to(tx, ty, args.rounds, args.stop_units, args.target)

    # 走不通才绕中间点：落点已经在院子里时，直走就能到，不会白绕一圈
    if code == 3 and args.via:
        via = load_targets().get("targets", {}).get(args.via)
        if not via:
            print(f"中间点表里没有: {args.via}")
            return code
        print(f"\n直走不通 → 先绕中间点「{args.via}」({via['x']:.0f}, {via['y']:.0f})")
        via_code = walk_to(float(via["x"]), float(via["y"]), max(6, args.rounds // 2),
                           500.0, args.via, interact=False)
        if via_code == 0:
            code = walk_to(tx, ty, args.rounds, args.stop_units, args.target)
        else:
            print("中间点也没走到，放弃")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
