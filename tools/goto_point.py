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
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.align import align_bearing  # noqa: E402
from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.nav.astar import path_world  # noqa: E402
from jx3auto.features.nav.grid import GridMap  # noqa: E402
from jx3auto.features.nav.interact import ensure_interact_target  # noqa: E402
from jx3auto.features.nav.plan import block_point_ahead_unless_goal, next_waypoint, path_goal_index  # noqa: E402
from jx3auto.features.flight.coords import read_coords, read_coords_robust  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for  # noqa: E402
from jx3auto.features.flight.targets import load as load_targets  # noqa: E402

UNITS_PER_SECOND = 313.0   # 步行速度（实测 302~324）
UNITS_PER_CHI = 65.0       # 1 尺 ≈ 65 坐标单位（两点交叉验证：409/6.3=64.9、1364/21=65.0）
STOP_UNITS = 190.0         # 约 3 尺，进交互范围（实测 2.2~2.7 尺按 F 有效，3.5 尺无效）
TURN_THRESHOLD = 15.0      # 偏差超过这个角度就先转
MAX_WALK = 3.1             # 单次最多走这么久（远处大步提速；近处会自动收小，见 step_len）
CLIFF_DROP = 5000.0        # 一步之内掉这么多单位（≈77 尺）就当悬崖，标记禁行
# 读条进度文字（如「积雪 (1.25/3.00)」「参悟 0.0/60.00」）：屏幕下方中央。
CAST_BAR_REGION = (1000, 860, 660, 220)   # x, y, w, h（全屏 2560x1351）
CAST_BAR_RE = re.compile(r"\d+(?:\.\d+)?\s*/\s*\d+\.\d+")


def is_cast_bar(text: str) -> bool:
    """OCR 出来的一行是不是读条进度数字（形如 1.25/3.00、0.0/60.00）。"""
    return bool(CAST_BAR_RE.search(text or ""))
CLOSE_UNITS = 600.0        # 6 尺以内：不进 align 的微调循环
ACCEPT_UNITS = 200.0       # 回合用尽时，3 尺以内才算到位（实测 3.5 尺按 F 无效）
STALL_EPS = 120.0          # 距离变近这么多才算「有进步」——大于坐标噪声（±50），小于正常步长
COARSE_TURN = 30.0         # 偏差超过这个先粗转一次（近处也转，保证大方向大致对）

NAV_MEMORY = ROOT / "data" / "nav" / "learned.json"   # 撞过的墙记在这儿，下次直接用


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


_OCR = None


def _get_ocr():
    """RapidOCR 引擎只初始化一次（每次 new 约 1 秒）。"""
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR = RapidOCR()
    return _OCR


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True, help="目标点名字（来自 data/quest_targets.json）")
    parser.add_argument("--stop-units", type=float, default=STOP_UNITS)
    parser.add_argument("--rounds", type=int, default=14)
    parser.add_argument("--key", default="f", help="到达后按的交互键")
    parser.add_argument("--no-interact", action="store_true")
    parser.add_argument("--via", default="", help="直走不通时先绕的中间点名（例如墙上缺口）")
    parser.add_argument("--path", default="",
                        help="按录好的航点路径走（data/nav/paths/<名字>.json），不走 A* 规划")
    parser.add_argument("--fresh", action="store_true", help="忽略已学到的墙，从空地图开始")
    parser.add_argument("--jump-gap", type=int, default=220,
                        help="二段跳两下空格的间隔（毫秒，默认 220）")
    parser.add_argument("--trace-time", action="store_true",
                        help="每轮打印「距上一轮」的耗时（排查走路走两步停一下）")
    parser.add_argument("--interact-name", default="",
                        help="到达后按 F 前先确认右侧交互列表第一条是这个 NPC"
                             "（默认取目标点表里的 interact_name）")
    args = parser.parse_args()

    target = load_targets().get("targets", {}).get(args.target)
    if not target:
        print("目标点表里没有:", args.target)
        return 1
    interact_name = str(args.interact_name or target.get("interact_name", "") or "").strip()
    compass = json.loads((ROOT / "models" / "compass.json").read_text(encoding="utf-8"))
    world_to_compass = float(compass["offset"])
    arrow_to_compass = float(compass["arrow_offset"])

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_game_window

    info = find_game_window()
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    heading_reader = MinimapHeading()

    def grab():
        return grab_window(info)

    def coords(frame=None):
        # 单次读（连续性/截断守卫在 reader 里兜着）。4 次采样一轮多花 ~0.5 秒
        # （2026-12-21 提速：一轮 2~4 秒只走 1~2 尺，有效速度只有理论 1/4）。
        got = read_coords(frame if frame is not None else grab())
        if got is None:
            got = read_coords(grab())
        return got

    def heading(frame=None):
        """单次读朝向（箭头静止时很稳，3 次取中位每轮多花 ~0.3 秒）。"""
        got = heading_reader.angle(frame if frame is not None else grab(), max_jump=180.0)
        if got is None:
            return None
        return (got + arrow_to_compass) % 360.0

    tx, ty = float(target["x"]), float(target["y"])
    # --path：沿录好的航点走（走路路线的转向是鼠标转的，键回放复制不出来）。
    path_waypoints: list[tuple[float, float]] | None = None
    path_jumps: set[int] = set()
    if args.path:
        path_file = ROOT / "data" / "nav" / "paths" / f"{args.path}.json"
        try:
            path_data = json.loads(path_file.read_text(encoding="utf-8"))
            path_waypoints = [(float(p[0]), float(p[1])) for p in path_data["waypoints"]]
            path_jumps = {int(i) for i in (path_data.get("jumps") or [])}
        except (OSError, json.JSONDecodeError, KeyError, TypeError, IndexError, ValueError) as error:
            print(f"航点路径读不了：{error}")
            return 1
        if len(path_waypoints) < 2:
            print("航点路径点太少")
            return 1
        # 2026-12-23：以前这里把目标 tx,ty 改成了路径终点，结果「--path qiqi_to_snow」
        # 走向了 (17847,9792)，离真正的 积雪-刷新点1 (17637,9327) 还差 7.9 尺，
        # 扫雪在错误地点等了 30 轮。目标点必须始终以任务坐标为准，路径只负责指路；
        # 路径终点离目标还远时，把目标追加成最后一个航点接着走。
        path_end = path_waypoints[-1]
        if math.hypot(tx - path_end[0], ty - path_end[1]) > 150.0:
            path_waypoints.append((tx, ty))
        print(f"按航点路径走「{args.path}」：{len(path_waypoints)} 个航点"
              f" · 路径终点 ({path_end[0]:.0f},{path_end[1]:.0f})"
              f" → 目标 ({tx:.0f},{ty:.0f})")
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
        """规划式行走：网格 A* 选航点，撞墙标图 + 脱困，到位后（看到【F】提示）按 F。

        核心约定（2026-12-05 重写，把前几晚的教训写进结构里）：
        - **读不到朝向就不走路**：新进程第一轮箭头还没认出来时，heading() 是 None，
          之前会「不看方向直接按 W 冲」，昨晚「怎么在往前跑啊」就是它。
        - **按 F 前必须真的看到【F】提示**：坐标距离有噪声、目标点也可能不准，
          只有屏幕中央出现【F】才说明进了交互范围——空按、到位没反应都是因为它。
        - **卡住 = 距离没明显变近**，阈值取噪声的 2~3 倍，不再和噪声同量级乱抖。
        """
        grid = load_grid()
        goal_cell = grid.to_cell(goal_x, goal_y)
        escaped = 0
        best_dh = float("inf")     # 历史最近距离
        wander = 0                 # 连续多少轮「在动但没靠近」
        no_heading = 0             # 连续多少轮读不到朝向
        interact_fails = 0         # 连续多少次 F 交互没对上对话（防死循环）
        blocked_count = 0
        wp_index = [-1]            # 航点跟随：当前航点下标（-1=还没定，取离自己最近的那个）
        jumped_wps: set[int] = set()   # 已经跳过哪些跳跃点（避免反复跳）
        round_index = 0
        attempts = 0
        max_attempts = rounds * 5
        print(f"「{label}」按网格规划走（{grid.cell_units / UNITS_PER_CHI:.0f} 尺一格）")

        def f_prompt() -> bool:
            """屏幕中央有没有【F】/「F」交互提示——这是「真在交互范围」的唯一可靠信号。"""
            x, y, w, h = (700, 300, 1500, 500)
            crop = grab()[y : y + h, x : x + w]
            result, _ = _get_ocr()(crop)
            for row in result or []:
                if len(row) < 2:
                    continue
                text = str(row[1])
                if "F" in text and ("[" in text or "【" in text):
                    return True
            return False

        def dialog_open() -> bool:
            """左侧是不是真正打开了任务对话面板。

            不能只看「有没有文字」：左上角血量数字（2820/2820）、聊天栏也在这一块，
            永远有字（2026-12-20 实测：误判成对话已开，其实按 F 进了于睿的过场）。
            对话面板的特征文字：任务名（纯阳·…）、勤修不辍、活动任务等。
            """
            # 裁剪到对话面板那块（x 40~660）——再宽就会把右边 NPC 的名牌
            # （「纯阳·守卫」在 x≈708）也算进来，又是误判（2026-12-20 实测）。
            crop = grab()[110:780, 40:660]
            result, _ = _get_ocr()(crop)
            for row in result or []:
                if len(row) < 2:
                    continue
                # 2026-12-28：NPC 名牌「<纯阳·守卫>」里的「纯阳·」会误判成对话已开
                text = re.sub(r"<[^<>]*>", "", str(row[1]))
                if ("纯阳·" in text or "勤修不辍" in text or "活动任务" in text
                        or "接受任务" in text or "交任务" in text or "画灵符" in text):
                    return True
            return False

        def casting() -> bool:
            """屏幕下方中央有没有读条进度（形如「积雪 (1.25/3.00)」「参悟 0.0/60.00」）。

            2026-12-26 实跑读碑：按 F 后【F】提示还在，press_interact 以为没进交互
            范围又让角色转向/前进，把读条打断（两次，第三次才成）。读条时进度条
            一定在，认出它就当作交互已生效，原地等，不再动。
            """
            x, y, w, h = CAST_BAR_REGION
            crop = grab()[y : y + h, x : x + w]
            result, _ = _get_ocr()(crop)
            for row in result or []:
                if len(row) >= 2 and is_cast_bar(str(row[1])):
                    return True
            return False

        def press_interact() -> bool:
            """按 F 并确认交互真的生效。

            「没有对话面板但确实按对了」的情况（2026-12-22 扫雪实测）：
              - 读条类交互（扫雪/抄碑）：按 F 后【F】提示消失，没有对话面板；
              - 进过场：F 提示也消失、UI 隐藏。
            只要按完【F】提示消失就说明按对了，**不再按 ESC 去「清屏」**
            （主人 2026-12-22：扫雪时反复 ESC 清屏、在点上等半天）。
            2026-12-26：有些读条（读碑）F 提示还在——必须认出下方的读条进度条，
            当作交互已生效并原地等，不能再转向/前进把读条打断。
            只有 F 提示还在且没有读条（说明没进交互范围）才返回 False 让调用方继续靠近。
            """
            if interact_name:
                # 2026-12-23：站位稍偏时右侧交互列表第一条可能是旁边的 NPC
                # （山木【F】），按 F 会打开他的剧情对话、UI 全隐藏。
                # 主人：先 ESC 退出，朝目标方向走一小步，等目标跑到列表第一条再按 F。
                # 不能写死按 D（相机朝向一变 D 就变成往左了）→ nudge_closer 按地图方位走。
                if not ensure_interact_target(grab, keys, interact_name, toward=nudge_closer):
                    print(f"    交互列表第一条不是「{interact_name}」→ 先不按 F")
                    return False
            keys.press(args.key, hold_ms=60)
            time.sleep(0.8)
            if dialog_open():
                print(f"已按 {args.key}")
                return True
            if casting():
                print(f"已按 {args.key}（读条中）→ 原地等读条，不再移动")
                return True
            if not f_prompt():
                print(f"已按 {args.key}（没有对话面板：读条/过场，按到达处理）")
                return True
            # 读条进度可能晚半拍出来：再等一会儿看一眼，别急着把人挪走打断读条
            time.sleep(0.6)
            if dialog_open():
                print(f"已按 {args.key}")
                return True
            if casting():
                print(f"已按 {args.key}（读条中）→ 原地等读条，不再移动")
                return True
            if not f_prompt():
                print(f"已按 {args.key}（没有对话面板：读条/过场，按到达处理）")
                return True
            print("    按 F 后【F】提示还在（没进交互范围）→ 不按 ESC，继续靠近")
            return False

        def nudge_closer() -> None:
            """按 F 点到旁边的 NPC 了 → 朝目标再挪一小步，让自己比旁边那个更近。"""
            dx2, dy2 = goal_x - here.x, goal_y - here.y
            brg = (90.0 - math.degrees(math.atan2(dy2, dx2))) % 360.0
            align_bearing(brg, heading, keys, tol=10.0, rounds=3, fine=False)
            keys.key_down("w")
            time.sleep(0.25)
            keys.key_up("w")
            time.sleep(0.35)

        def escape(phase: int) -> None:
            """撞墙后的物理脱困。

            顺序按「失败代价」排：**先跳**（主人 2026-12-06 指点：小台阶跳一下就上去，
            而跳失败只是落回原地，几乎无代价）→ 再后退+转向（贴墙先退再转）→ 二段跳
            → 反向绕 → 最后才怀疑朝向读反、掉头 180°。
            """
            if phase == 0:
                print("     先试跳跃（小台阶最常见，失败也只是落回原地）")
                do_jump(double=False)
            elif phase == 1:
                print("     后退一步 → 左转再走")
                keys.key_down("s"); time.sleep(0.6); keys.key_up("s"); time.sleep(0.2)
                keys.turn_key(turn_key_for(-50), deg_to_ms(50)); time.sleep(0.2)
                keys.key_down("w"); time.sleep(1.0); keys.key_up("w")
            elif phase == 2:
                print("     试二段跳（更高一点的台阶/石头）")
                do_jump(double=True)
            elif phase == 3:
                print("     后退一步 → 右转再走")
                keys.key_down("s"); time.sleep(0.6); keys.key_up("s"); time.sleep(0.2)
                keys.turn_key(turn_key_for(50), deg_to_ms(50)); time.sleep(0.2)
                keys.key_down("w"); time.sleep(1.0); keys.key_up("w")
            else:
                print("     掉头 180 度重试（怀疑朝向读反了）")
                keys.turn_key(turn_key_for(180), deg_to_ms(180)); time.sleep(0.4)
                keys.key_down("w"); time.sleep(0.9); keys.key_up("w")

        def mark_wall_ahead(here, waypoint) -> None:
            """把正前方那一格标成墙，下一轮 A* 自己绕。"""
            nonlocal blocked_count
            cell = block_point_ahead_unless_goal(grid, (here.x, here.y), waypoint, (goal_x, goal_y))
            if cell is None:
                print("     前方就是目标格 → 不标墙（目标点不会是墙）")
                return
            save_grid(grid)      # 学到就存，别等走完
            blocked_count += 1
            print(f"     撞住了 → 标记墙 {cell}（累计 {blocked_count} 格）")

        pending = None   # 上一轮走完后的结果，留到下一轮这帧坐标上判定（省一次抓屏+OCR）
        last_round_at = 0.0

        while round_index < rounds and attempts < max_attempts:
            attempts += 1
            # 2026-12-25 提速：一轮用同一张截图读「倒地 + 坐标 + 朝向」（截图 0.23s/张），
            # 倒地 OCR 0.56s/次 → 改为隔轮检查，正常走路省一半。
            # 2026-12-26 再提速：倒地 OCR 一次 0.6~2s → 改为每 4 轮检查一次；
            # 走完不再单独抓屏读坐标判定，复用下一轮开头这帧。
            frame = grab()
            here = coords(frame)
            if here is None:
                print(f"  读不到坐标，重试（第 {attempts} 次采样）")
                time.sleep(0.1)
                continue

            # 上一轮走完的结果（悬崖/撞住/原地打转）在拿到新坐标后立刻判定
            if pending is not None:
                prev, wp_prev, step_prev, dh_prev = pending
                pending = None
                moved = math.hypot(here.x - prev.x, here.y - prev.y)
                wp_after = math.hypot(wp_prev[0] - here.x, wp_prev[1] - here.y)
                dh_after = math.hypot(goal_x - here.x, goal_y - here.y)

                # 悬崖：一步之内掉太多，说明刚才是在往下跳崖，标记危险格并退回来
                if here.z < prev.z - CLIFF_DROP:
                    drop = prev.z - here.z
                    cell = grid.mark_hazard(here.x, here.y)
                    save_grid(grid)
                    print(f"     ⚠ 脚下掉了 {drop:.0f} 单位（≈{drop / UNITS_PER_CHI:.0f} 尺）→ 标记危险格 {cell}，退回来")
                    keys.key_down("s"); time.sleep(0.7); keys.key_up("s")
                    continue

                if moved < 12:
                    # 真没动 = 撞正前方了
                    mark_wall_ahead(prev, wp_prev)
                    escaped += 1
                    escape(escaped % 5)
                    time.sleep(0.3)
                    if blocked_count > 80:
                        print("  标记的墙太多，地形可能过于复杂，先停下")
                        return 3
                    continue

                # 动了但没更近：连续三轮才算「前面有东西挡着」，按撞住处理。
                # 2026-12-26：以前只按「离目标更近了」算进度，绕路（A* 绕开已知墙）时
                # 离目标可能几轮都不变近甚至变远，就被当成撞住、再把绕行方向前方标成墙，
                # 越标越绕。现在还要看「朝当前航点是否真的在靠近」，才算有进度。
                if dh_after < dh_prev - STALL_EPS or wp_after < step_prev - STALL_EPS / 2:
                    wander = 0
                else:
                    wander += 1
                    print(f"     没靠近但在动（{wander}/3，可能在绕路或朝向偏）")
                    if wander >= 3:
                        print("     连续三轮没靠近 → 按撞住处理")
                        mark_wall_ahead(prev, wp_prev)
                        escaped += 1
                        escape(escaped % 5)
                        wander = 0
                        time.sleep(0.3)
                        if blocked_count > 80:
                            print("  标记的墙太多，地形可能过于复杂，先停下")
                            return 3

            if attempts % 4 == 1 and is_downed(frame):
                keys.key_up("w")
                print("角色倒地（重伤），先原地疗伤再来")
                return 4
            round_index += 1
            dh = math.hypot(goal_x - here.x, goal_y - here.y)

            if dh < best_dh - STALL_EPS:
                best_dh = dh

            # 到位：真的进了交互范围，直接按
            if dh <= stop_units:
                print("已进入交互范围")
                if interact and not args.no_interact:
                    if press_interact():
                        return 0
                    interact_fails += 1
                    if interact_fails >= 3:
                        print("    交互试了 3 次没对上对话（读条类/无对话）→ 按到达处理")
                        return 0
                    nudge_closer()
                    continue
                return 0

            # 落地后先看距离：已经能看到【F】提示就直接交互，不必先转朝向。
            # 主人 2026-12-14 观察：回放落地后角色就在目标旁边，却还要先做一轮
            # 「读朝向→转向」才交互，白白多花 1~2 秒；交互只看有没有【F】提示。
            if interact and not args.no_interact and dh <= 520.0 and f_prompt():
                print("已进入交互范围（看到【F】提示），直接交互")
                if press_interact():
                    return 0
                interact_fails += 1
                if interact_fails >= 3:
                    print("    交互试了 3 次没对上对话（读条类/无对话）→ 按到达处理")
                    return 0
                nudge_closer()
                continue

            if path_waypoints is not None:
                # 航点跟随：先推进索引（离当前航点足够近就换下一个），再只朝当前航点走。
                # 不能直接用 next_waypoint(waypoints)：它每次返回「第一个超过阈值的点」，
                # 走过第一个航点后还会指回去，角色就在前两个航点间来回摆（2026-12-06 实测）。
                if wp_index[0] < 0:
                    # 从离自己最近的航点开始：支持「走到一半中断、从当前位置续走」
                    wp_index[0] = min(
                        range(len(path_waypoints)),
                        key=lambda i: math.hypot(here.x - path_waypoints[i][0],
                                                 here.y - path_waypoints[i][1]),
                    )
                # 推进索引：离得够近 **或者已经越过** 都算过。
                # 只判「近」不够：步长放大后一步能冲过航点 5~8 尺，距离永远
                # 落不回 150 单位内，索引不前进→下一个航点在身后→掉头→再冲过头，
                # 角色就在原地来回摆（2026-12-13 实测 40 轮只走 17 尺）。
                while wp_index[0] < len(path_waypoints) - 1:
                    cur = path_waypoints[wp_index[0]]
                    if math.hypot(here.x - cur[0], here.y - cur[1]) < 150.0:
                        wp_index[0] += 1
                        continue
                    prev = (path_waypoints[wp_index[0] - 1]
                            if wp_index[0] > 0 else (here.x, here.y))
                    ax, ay = cur[0] - prev[0], cur[1] - prev[1]
                    norm = math.hypot(ax, ay)
                    if norm > 1.0:
                        # 沿「上一航点→当前航点」方向的投影为正 = 已经越过
                        proj = ((here.x - cur[0]) * ax + (here.y - cur[1]) * ay) / norm
                        if proj > 120.0:
                            wp_index[0] += 1
                            continue
                    break
                # 跳跃点（录制时按过空格的地方）：走到跟前主动跳一下。
                # 雪区那段有个小台阶，只走不跳会一直撞住（2026-12-13 实测）。
                _wp = path_waypoints[wp_index[0]]
                if (wp_index[0] in path_jumps and wp_index[0] not in jumped_wps
                        and math.hypot(here.x - _wp[0], here.y - _wp[1]) < 320.0):
                    print("     跳跃点 → 跳一下（台阶）")
                    do_jump(double=False)
                    jumped_wps.add(wp_index[0])
                    time.sleep(0.3)
                # 2026-12-26 提速：以前每轮只瞄当前这一个航点（间距 ~310 单位，走 1 秒就停），
                # 现在一口气瞄前方 step_units 内最远的航点（不跨未跳过的跳跃点、不抄近路），
                # 少停几次，也少一次转向/对齐的开销。
                if dh > 1300.0:
                    path_step = 950.0
                elif dh > 400.0:
                    path_step = 500.0
                else:
                    path_step = 190.0
                goal_index = path_goal_index(
                    path_waypoints, wp_index[0], (here.x, here.y), path_step,
                    corner_tol=120.0, jumps=path_jumps, jumped=jumped_wps,
                )
                path = [(here.x, here.y), path_waypoints[goal_index]]
            else:
                path = path_world(grid, (here.x, here.y), (goal_x, goal_y))
            if path is None:
                print(f"  已知区域内走不通（已标 {blocked_count} 格墙）")
                return 3
            end_cell = grid.to_cell(path[-1][0], path[-1][1])
            relaxed = end_cell != goal_cell   # 目标格被墙占，只能到旁边
            if path_waypoints is None and math.hypot(
                path[-1][0] - goal_x, path[-1][1] - goal_y
            ) > 1.0:
                # 网格路径的终点是格子中心，离真实目标点可能差半个格。
                # 目标格被记成墙时 A* 更只会走到邻格中心（差一整格 ≈5 尺），
                # 角色就停在旁边兜圈。目标坐标来自任务点/坐标表，是真值：
                # 把真实目标点接到路径末尾，直接朝它走过去。
                path = list(path) + [(goal_x, goal_y)]
            reachable_stop = stop_units

            if dh <= reachable_stop:
                # 距离已经够近，但按不按 F 取决于真看到交互提示——看不到就继续小步靠近
                if interact and not args.no_interact and f_prompt():
                    print("已进入交互范围（看到【F】提示）")
                    if press_interact():
                        return 0
                    interact_fails += 1
                    if interact_fails >= 3:
                        print("    交互试了 3 次没对上对话（读条类/无对话）→ 按到达处理")
                        return 0
                    continue
                if relaxed:
                    print("     （目标格被记成墙，但已朝真实目标点靠近，还没看到【F】提示，继续靠）")

            # 自适应步长：远的时候一步跨远点（少停几次），近的时候收小（保精度）。
            # 原先是固定半格(2.5 尺)，每轮「走 0.5 秒→停下读坐标→再走」，
            # 光读坐标的停顿就吃掉一半时间（实测有效速度只有真实步速的 40%）。
            if path_waypoints is not None:
                step_units = path_step
            else:
                step_units = grid.cell_units * (1.6 if dh > 1300.0 else (1.0 if dh > 400.0 else 0.5))
            waypoint = next_waypoint(path, (here.x, here.y), step_units)
            if waypoint is None:
                print("  规划结果为空")
                return 3

            dx, dy = waypoint[0] - here.x, waypoint[1] - here.y
            step_len = math.hypot(dx, dy)
            bearing = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
            now_heading = heading(frame)
            diff = None if now_heading is None else normalize(bearing - now_heading)
            diff_txt = "?" if diff is None else f"{diff:+.0f}"
            print(
                f"  第 {round_index} 轮：距目标 {dh / UNITS_PER_CHI:.1f} 尺"
                f"｜航点 ({waypoint[0]:.0f},{waypoint[1]:.0f})｜差 {diff_txt}"
            )
            if args.trace_time:
                now_ts = time.time()
                gap = now_ts - last_round_at if last_round_at else 0.0
                last_round_at = now_ts
                print(f"     [time] 距上一轮 {gap:.2f}s")

            # 读不到朝向绝不盲走——这是最高优先级的一条
            if now_heading is None:
                no_heading += 1
                print(f"    读不到朝向（{no_heading}/5），不盲走，稍等重试")
                if no_heading >= 5:
                    print("  连续读不到朝向，停下（检查小地图/界面缩放）")
                    return 5
                time.sleep(0.25)
                continue
            no_heading = 0

            # 偏差大先粗转一次（近处也转，保证大方向大致对，避免原地乱走）
            if abs(diff) > COARSE_TURN:
                # 闭环粗转（Turner 按实测转速自校正）。旧的固定 deg_to_ms 按 200°/s
                # 估算，实际转速偏差大时会转过头、左右摆（2026-12-16 在柒柒 6 尺处
                # 实测：差 +8 → +123 → +90 → +60 一直收敛不了）。
                align_bearing(bearing, heading, keys, tol=TURN_THRESHOLD, rounds=5, fine=False)
            elif abs(diff) > TURN_THRESHOLD and dh > CLOSE_UNITS:
                # 中等偏差且离得还远：走闭环精调（含鼠标微调）
                align_bearing(bearing, heading, keys, tol=TURN_THRESHOLD, rounds=3)
            # 2026-12-29 提速：转完不在原地 continue 重读一遍「截图+坐标+朝向」——
            # 转是原地转的，位置和航点都没变，直接接着走这一轮（每轮省 0.3~0.5 秒）。

            walk = min(MAX_WALK, max(0.15, step_len / UNITS_PER_SECOND))
            keys.key_down("w")
            time.sleep(walk)
            keys.key_up("w")
            time.sleep(0.08)
            pending = (here, waypoint, step_len, dh)

        # 轮次用尽：已经足够近才算到达（按 F 前仍要看到【F】提示）
        if best_dh <= max(stop_units * 1.6, grid.cell_units, ACCEPT_UNITS):
            if interact and not args.no_interact and f_prompt():
                print(f"「{label}」轮次用尽但最近已到 {best_dh / UNITS_PER_CHI:.1f} 尺，且看到【F】提示，按到达处理")
                if press_interact():
                    return 0
            print(f"「{label}」轮次用尽，最近 {best_dh / UNITS_PER_CHI:.1f} 尺但没看到【F】提示，不算到位")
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
