"""按录好的路线回放一遍（真人的按键时序，服务端原子执行）。

为什么不用「现场读段位再补按键」：一次循环要两次 OCR（0.3~0.5 秒），
而大轻功要求双击 W 间隔 90 毫秒、纵跃间隔两三百毫秒——追不上，人只能在地上起跳。

用法：
  # 先看看这条路线的信息（不按键）
  python tools/route_replay.py --route data/flights/yiji_233336 --dry-run

  # 真正回放（角色要站在录制起点附近）
  python tools/route_replay.py --route data/flights/yiji_233336

做不到的事：录制里没有「朝向」，所以起点朝向要事先对好用（fly_to --align-only 或手动）。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.align import align_bearing  # noqa: E402
from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.death import is_downed  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for  # noqa: E402
from jx3auto.features.flight.replay import (  # noqa: E402
    CORRECT_MAX_DEG,
    DEVIATION_LIMIT_UNITS,
    START_TOLERANCE_UNITS,
    aim_point,
    bearing_between,
    correction_angle,
    correction_is_sane,
    inject_hold,
    distance,
    distance_to_path,
    held_at,
    expected_position,
    initial_bearing,
    load_route,
    prepare_route,
    route_has_takeoff,
    start_ok,
)

UNITS_PER_CHI = 65.0
MONITOR_EVERY_S = 0.25
RELEASE_GRACE_S = 1.5



def _next_space_lead(timeline: list[dict], elapsed: float) -> float | None:
    """距离下一次「录制的空格按下」（纵跃 / 进入下一段轻功）还有多少秒。

    空中转视角只是改了镜头方向，方向要到下一次纵跃才真正生效（主人 2026-12-16
    指出）。所以纠偏要卡在那个空格前一点点注入转向，而不是随便什么时候转；
    也不能自己补空格——那会打乱录制的空格式节奏，后面的时间线就对不上了。
    """
    best = None
    for event in timeline:
        if event.get("key") == "space" and event.get("down") and event["dt"] > elapsed:
            lead = event["dt"] - elapsed
            if best is None or lead < best:
                best = lead
    return best


def route_is_flight(track: list[tuple[float, float, float]], timeline: list[dict] | None = None) -> bool:
    """路线是飞行还是走路？看**平滑后**的瞬时速度高分位 + 起手按键模式。

    - 不能看平均速度：会被站桩时长拉低（A 段平均只有 345 单位/秒，实际是飞的）。
    - 也不能看相邻两点的瞬时速度：坐标 OCR 有几十单位抖动，0.1 秒间隔上抖动
      放大成上千单位/秒，步行路线会被判成飞行（2026-12-05 实测又踩了一次）。
      所以按 0.4 秒窗口算位移速度。
    - 速度分位会漏掉「走+飞」混合路线，再补一个起手按键模式（双击 W + 空格）。
    飞行 1250~2500 单位/秒，走路封顶约 500。
    """
    if len(track) < 4:
        return False
    speeds = []
    index = 0
    for start in range(len(track)):
        while index < len(track) and track[index][0] - track[start][0] < 0.4:
            index += 1
        if index >= len(track):
            break
        a, b = track[start], track[index]
        dt = b[0] - a[0]
        if dt <= 0:
            continue
        speeds.append(math.hypot(b[1] - a[1], b[2] - a[2]) / dt)
    if not speeds:
        return bool(timeline) and route_has_takeoff(timeline)
    speeds.sort()
    p90 = speeds[min(len(speeds) - 1, int(len(speeds) * 0.9))]
    if p90 > 1200.0:
        return True
    return bool(timeline) and route_has_takeoff(timeline)


def _land_safely(keys, grab=None, read_coords=None, log=print) -> None:
    """空中收尾：空格 → 双击 W（进轻功「垂直下落」形态）→ 落地后松 W。

    2026-11-29 两次实测教训：
      1. 只松 W = 转滑行，会继续往前飘（冲下悬崖摔死）；
      2. 只按空格 = 自由落体，半空中也会摔死。
    正确动作是空格之后补一下双击 W，进入「垂直下落」的轻功形态，
    有控制地往下沉，落地再松手。
    """
    try:
        log("  收尾：空格 → 双击 W（垂直下落轻功）→ 落地松手")
        keys.press("space", 60)
        time.sleep(0.12)
        keys.dash()
        # 等落地：z 不再变化就算着了（最多等 8 秒）
        if read_coords is not None and grab is not None:
            last_z = None
            stable = 0
            for _ in range(40):
                time.sleep(0.2)
                now = read_coords(grab())
                if now is None:
                    continue
                if last_z is not None and abs(now.z - last_z) < 150:
                    stable += 1
                    if stable >= 3:
                        log(f"  已落地（z≈{now.z:.0f}）")
                        break
                else:
                    stable = 0
                last_z = now.z
        else:
            time.sleep(2.0)
    finally:
        keys.key_up("w")
        keys.release_all()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--route", required=True, help="录制目录（含 keys.jsonl / coords.jsonl）")
    parser.add_argument("--tolerance", type=float, default=START_TOLERANCE_UNITS,
                        help="起点允许的偏差（坐标单位，1300 ≈ 20 尺）")
    parser.add_argument("--deviation", type=float, default=DEVIATION_LIMIT_UNITS,
                        help="运行中「横向」偏离航线多少就中止（坐标单位，4000 ≈ 60 尺）")
    parser.add_argument("--dry-run", action="store_true", help="只打印路线信息，不按键")
    parser.add_argument("--no-monitor", action="store_true", help="回放期间不监控轨迹（不推荐）")
    parser.add_argument("--no-align", action="store_true", help="不对朝向（默认按录制起点的位移方向自动对齐）")
    parser.add_argument("--align-only", action="store_true",
                        help="只按录制起点方向对齐朝向，不回放按键（可以先肉眼确认朝向）")
    parser.add_argument("--max-seconds", type=float, default=0.0,
                        help="只回放到第 N 秒就停（>0 生效，用于分段验证）")
    parser.add_argument("--segment", type=float, default=0.0,
                        help="分段回放每段秒数；0（默认）= 连续播放，不打断时间线")
    parser.add_argument("--correct", dest="correct", action="store_true", default=True,
                        help="段间按航线目标点纠偏（默认开）")
    parser.add_argument("--no-correct", dest="correct", action="store_false",
                        help="关闭段间纠偏")
    parser.add_argument("--correct-tol", type=float, default=6.0,
                        help="朝向偏差超过多少度才纠（默认 6°）")
    parser.add_argument("--correct-max", type=float, default=CORRECT_MAX_DEG,
                        help="单次纠偏角超过多少度就判为读数异常、跳过（默认 45°）")
    parser.add_argument("--inject-cooldown", type=float, default=1.2,
                        help="两次空中纠偏之间至少隔多久（秒），避免同向按键叠加")
    parser.add_argument("--land-above", type=float, default=0.0,
                        help="横向偏离超过这么多（坐标单位）就提前收手；**默认 0=关闭**。"
                             "实测：空中松手会直接坠落摔死，继续飞最多把落点飞偏，"
                             "所以宁可飞偏也不要中途放手（2026-12-02 连摔两次后定的）")
    parser.add_argument("--trace-heading", action="store_true",
                        help="回放时打印每一拍的朝向采样（排查朝向读数跳变）")
    parser.add_argument("--trace-stage", action="store_true",
                        help="回放时每拍读取并打印轻功段位（排查空中状态丢失/二段跳）")
    parser.add_argument("--correct-at", type=float, default=0.0,
                        help="横向偏离超过这么多（坐标单位，1600≈25尺）才注入纠偏")
    parser.add_argument("--ahead", type=float, default=3.0,
                        help="纠偏时朝「当前进度 + 这么多秒」的航线点飞")
    parser.add_argument("--extra-tail", type=float, default=0.0,
                        help="在「按到达裁剪」之后再额外裁掉这么多秒（落地后走过去那段）")
    parser.add_argument("--land", choices=("none", "vertical"), default="none",
                        help="收尾方式：none=只松手（默认，回放录制里的落地操作）；"
                             "vertical=补一套空格+双击W（实测不可靠，只留给特殊路线）")
    parser.add_argument("--trim-tail", type=float, default=5.0,
                        help="裁掉录制末尾这几秒（落地后站着不动那段），默认 5 秒")
    parser.add_argument("--walk-via", default="",
                        help="走不通时先绕的中间点名（墙上缺口之类）")
    parser.add_argument("--walk-target", default="",
                        help="回放结束后走到的目标点名（data/quest_targets.json 里的名字）")
    parser.add_argument("--walk-rounds", type=int, default=22,
                        help="落地后步行最多几轮")
    parser.add_argument("--no-trim", action="store_true",
                        help="不自动剪掉录制开头站着不动的那段（默认会剪）")
    args = parser.parse_args()

    route = load_route(ROOT / args.route if not Path(args.route).is_absolute() else args.route)
    timeline = route["timeline"]
    if not route["usable"]:
        print(f"这条录制不可用：按键事件 {len(timeline)} 条、坐标 {len(route['track'])} 个")
        print("（录制时游戏要在前台、用真实键盘操作，才有 keys.jsonl）")
        return 2

    # 真正的终点（裁尾巴之前记下，落地后要朝它走）
    route_end = route["track"][-1] if route["track"] else None

    # 清洗管线：剔滑行空格 → 剪站桩开头 → 按到达剪尾 → 可选额外剪尾
    route = prepare_route(
        route,
        no_trim=args.no_trim,
        trim_tail_s=args.trim_tail,
        extra_tail_s=args.extra_tail,
    )
    timeline = route["timeline"]

    end = route_end or route["track"][-1]
    print(f"路线：{route['dir']}")
    print(f"  按键 {len(timeline)} 条 · 时长 {route['duration']:.1f} 秒 · 轨迹点 {len(route['track'])} 个")
    print(f"  起点 ({route['track'][0][1]:.0f}, {route['track'][0][2]:.0f})"
          f" → 终点 ({end[1]:.0f}, {end[2]:.0f})")
    print(f"  回放结束时仍按着的键：{route['held'] or '无'}")
    if args.dry_run:
        print("\n前 8 个按键事件：")
        for event in timeline[:8]:
            print(f"  +{event['dt'] * 1000:6.0f}ms  {event['key']:6s} {'按下' if event['down'] else '松开'}")
        return 0

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_game_window
    from jx3auto.features.flight.coords import read_coords, read_coords_robust, reset_coord_reader

    info = find_game_window()
    ensure_foreground(info.hwnd, timeout_s=1.0)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应：python tools/keyserver_ctl.py start")
        return 3

    def grab():
        ensure_foreground(info.hwnd, timeout_s=0.6)
        return grab_window(info)

    from jx3auto.features.flight.cutscene import skip_cutscene

    def _skip_cutscene(where: str) -> bool:
        """过场对话（UI 隐藏、底部字幕）里读不到坐标：先按 F 推进/结束。"""
        pressed = skip_cutscene(grab, keys)
        if pressed:
            print(f"  {where}：检测到过场对话 → 按了 {pressed} 次 F 跳过（过场/读条中本就读不到坐标）")
            return True
        return False

    _skip_cutscene("起点校验前")

    # 起点校验必须多次采样 + 多次重试：单次 OCR 有约 5% 概率读错，偶尔整轮都读歪
    # （2026-11-25 实测一次报 10768 尺、一次报 1560 尺，实际只差 2 尺）
    here = None
    gap = None
    for attempt in range(3):
        got = read_coords_robust(grab, samples=6, need=3)
        if got is None and _skip_cutscene("读不到坐标"):
            got = read_coords_robust(grab, samples=6, need=3)
        if got is None:
            continue
        here = got
        ok, gap = start_ok((got.x, got.y), route["track"], args.tolerance)
        if ok:
            break
        print(f"  第 {attempt + 1} 次起点校验：偏 {gap:.0f} 单位（约 {gap / UNITS_PER_CHI:.0f} 尺），重试…")
        # 偏得离谱多半是识别器锁错框（稳定地读错），下一轮前强制重新检测
        if gap > UNITS_PER_CHI * 300:
            reset_coord_reader()
        time.sleep(0.3)
    if here is None:
        print("读不到当前坐标：确认「当前位置」显示开着、没有被其他面板挡住")
        return 4
    if not ok:
        print(f"起点不对：角色离录制起点 {gap:.0f} 单位（约 {gap / UNITS_PER_CHI:.0f} 尺），"
              f"允许 {args.tolerance / UNITS_PER_CHI:.0f} 尺")
        print("先把角色走到录制起点，或者重新录一条这条路线")
        return 5
    print(f"起点校验通过（偏 {gap:.0f} 单位 ≈ {gap / UNITS_PER_CHI:.1f} 尺）")

    # 录制里没有朝向，用开头的位移方向反推，回放前先对齐
    compass = json.loads((ROOT / "models" / "compass.json").read_text(encoding="utf-8"))
    offset = float(compass["arrow_offset"])
    reader = MinimapHeading()

    last_heading_samples: list[float] = []

    def heading() -> float | None:
        nonlocal last_heading_samples
        values = []
        for _ in range(3):
            got = reader.angle(grab(), max_jump=180.0)
            if got is not None:
                values.append(got)
            time.sleep(0.04)
        if not values:
            return None
        values.sort()
        last_heading_samples = list(values)
        return (values[len(values) // 2] + offset) % 360.0

    def stable_heading(spread: float = 20.0) -> float | None:
        """再读几次朝向：两次读数差太大就不信（小地图箭头偶尔会粘成别的形状）。

        2026-12-22 实测：角色只偏 1~2 尺时报出 差 -52.7° / +96.1° / -170°，
        照着转就会把航向拐歪，所以大偏角必须复核。
        """
        base = heading()
        if base is None:
            return None
        time.sleep(0.08)
        again = heading()
        if again is None:
            return None
        delta = abs((again - base + 180.0) % 360.0 - 180.0)
        return again if delta <= spread else None

    stage_reader = None
    if args.trace_stage:
        from jx3auto.features.flight.stage import STAGE_NAMES, StageReader

        stage_reader = StageReader(
            ROOT / "templates" / "flight" / "stage",
            region=(1140, 392, 1560, 445),
            allow_ocr=True,
            ocr_scale=6.0,
        )
    last_stage_sig = None

    route_bearing = initial_bearing(route["track"])
    if not args.no_align:
        bearing = route_bearing
        if bearing is None:
            print("录制开头几乎没有位移，推断不出朝向——跳过对齐（你确认角色朝向和录制时一致）")
        else:
            print(f"按录制起点方向对齐：目标 {bearing:.0f}°")
            # 只用键盘：站着不动时右键拖动只转镜头、不带角色，箭头读数不变，
            # 拖动档会「三点没反应」白费时间（2026-11-25 实测）。
            aligned, diff, _history = align_bearing(
                bearing, heading, keys, tol=4.0, rounds=14, fine=False
            )
            if not aligned:
                # 再试一轮：偶尔按键没被游戏接收（2026-12-25 喂龟去程：] 60ms 实测转 0°，
                # 两轮沉默后放弃，带着 +12° 偏差起飞，一路偏到 61 尺）。
                print("  对齐不到位，再试一轮…")
                time.sleep(0.3)
                aligned, diff, _history = align_bearing(
                    bearing, heading, keys, tol=4.0, rounds=8, fine=False
                )
            print(f"  对齐{'完成' if aligned else '没完全到位'}（差 {diff:+.1f}°）"
                  if diff is not None else "  对齐读数失败")
            if not aligned and not args.align_only:
                # 偏着起飞等于自己给自己加一个横向速度，后面纠偏追不回来。
                print(f"  起飞前朝向还差 {diff:+.1f}° → 不起飞（重新对齐后再试）" if diff is not None
                      else "  对齐读数失败 → 不起飞")
                keys.release_all()
                return 8

    if args.align_only:
        print("（--align-only：只对齐，不回放）")
        keys.release_all()
        return 0

    limit = route["duration"]
    if args.max_seconds and 0 < args.max_seconds < limit:
        limit = args.max_seconds
        print(f"只回放前 {limit:.0f} 秒（--max-seconds），到点后安全降落")

    # 播放前先把按键状态清干净：上一轮回放/早降可能留下按着的键，
    # 残留的 W 会让「双击 W 起手」失效——表现为起飞失败、位移 0（2026-12-02 实测，
    # 手动先 release_all 再起就一次成功）。
    keys.release_all()
    keys.clear_cancel()      # 清掉上次中止留下的取消标志，否则这轮 play 会立刻退出
    keys.clear_inject()
    keys.clear_heartbeat()
    keys.clear_play_clock()
    time.sleep(0.3)

    started = time.time()
    aborted_reason = None
    worst = 0.0
    early_land = False
    over_limit = False

    if args.no_monitor:
        print("开始回放（不监控）…")
        keys.clear_heartbeat()
        keys.play(timeline)
        time.sleep(max(0.0, route["duration"] + 0.5 - (time.time() - started)))
    elif args.segment <= 0:
        # 连续播放（默认）：时间线一口气放完，只在旁边监督。
        # 分段收放会「停放」时间线（客户端读坐标要 0.3~1.5 秒），而纠偏判断用的是
        # 墙上时间，两者错位后录制里的空格会落到错误的飞行阶段——2026-11-25 差点摔死。
        print("开始回放（连续播放，只监督 + 运行中注入纠偏）…")
        keys.clear_inject()
        keys.clear_heartbeat()
        keys.clear_play_clock()
        keys.play(timeline)
        # 用服务端真正开始回放的时刻当 elapsed 起点（差 0.3~1 秒会打乱纠偏时机）
        server_started = keys.play_started_epoch(timeout=2.0)
        if server_started is not None:
            started = server_started
        last_log = -99.0
        last_inject = -99.0
        last_death_check = -99.0
        launch_origin = None        # 起飞判定：4 秒内必须离开起点
        # 只有飞行路线才做起飞检测：走路路线 4 秒只挪一两百单位，
        # 用同一套阈值会把正常走路误判成“起飞失败”（2026-12-04 任务板→柒柒 实测）。
        is_flight = route_is_flight(route["track"], timeline)
        # 起飞检测的时刻跟着录制的第一个空格（大轻功起手）走：有的路线先走十几秒才起轻功
        # （2026-12-22 任务板→柒柒：空格在 12.8 秒，固定 4 秒一检在 8 秒时看到“只挪了
        # 0 单位”→ 误判起飞失败 → 退两步、转 55°、重放 → 主人看到的“方向偏了”）。
        first_space_dt = next(
            (ev["dt"] for ev in timeline if ev.get("key") == "space" and ev.get("down")), None)
        takeoff_check_at = (first_space_dt + 3.0) if first_space_dt is not None else 4.0
        launch_checked = False
        takeoff_retried = False

        def handle_takeoff(current, elapsed):
            """起飞失败检测 + 脱困重试。

            返回 'continue'（已脱困重放、本轮从头再来）、'break'（两次失败，中止）、
            None（正常继续监督）。
            """
            nonlocal launch_origin, launch_checked, takeoff_retried, started, last_inject, aborted_reason
            if launch_origin is None:
                launch_origin = (current.x, current.y)
                return None
            if launch_checked or not is_flight or elapsed < takeoff_check_at:
                return None
            launch_checked = True
            moved_from_start = distance(current.x, current.y, launch_origin[0], launch_origin[1])
            if moved_from_start >= 150:
                return None
            # 最常见的原因是紧贴着一棵树/一根柱子：轻功起不来。
            # 第一次失败先自己脱困再重放一遍（这一轮实际上什么都没发生，
            # 所以从头重放是安全的）；再失败才真的中止。
            keys.cancel_play()
            time.sleep(0.2)
            if not takeoff_retried:
                takeoff_retried = True
                print(f"  起飞失败（只挪了 {moved_from_start:.0f} 单位）→ 退两步换角度再试一次")
                keys.key_down("s")
                time.sleep(0.7)
                keys.key_up("s")
                keys.turn_key(turn_key_for(55), deg_to_ms(55))
                time.sleep(0.3)
                # 脱困转了角度，重放前必须把朝向校回航线方向，
                # 否则会带着 50 多度偏差起飞、一路飞到偏离上限（实测 72 尺被中止）
                if route_bearing is not None:
                    print("  脱困后重新对准航线朝向")
                    align_bearing(route_bearing, heading, keys, tol=5.0, rounds=6, fine=False)
                keys.clear_inject()
                keys.clear_heartbeat()
                keys.clear_play_clock()
                keys.play(timeline)
                retry_started = keys.play_started_epoch(timeout=2.0)
                started = retry_started if retry_started is not None else time.time()
                launch_origin = None
                launch_checked = False
                last_inject = -99.0
                return "continue"
            aborted_reason = (
                f"没起飞（只挪了 {moved_from_start:.0f} 单位，退过一步仍不行）——"
                "轻功值不足 / 被树或柱子顶住 / 有弹窗吃按键？"
            )
            return "break"

        while time.time() - started < limit:
            time.sleep(MONITOR_EVERY_S)
            heartbeat_age = keys.play_heartbeat_age()
            if heartbeat_age is not None and heartbeat_age > 3.0:
                aborted_reason = (
                    f"按键服务 {heartbeat_age:.0f} 秒没有回放心跳（服务可能已崩溃/卡死）"
                )
                print(f"  ⚠ {aborted_reason} → 回放中止")
                break
            frame = grab()
            current = read_coords(frame)
            if args.trace_stage and stage_reader is not None:
                stage_info = stage_reader.read(frame)
                label = STAGE_NAMES.get(stage_info.stage, str(stage_info.stage))
                if stage_info.seg:
                    label += f"·{stage_info.seg}段"
                print(f"     [段位] +{time.time() - started:4.1f}s {label}"
                      f"（{stage_info.src} {str(stage_info.raw)[:16]!r} {stage_info.score:.2f}）"
                      f" z={None if current is None else current.z}")
                # 段位变化时把这一帧的段位条存图：OCR 会把「鹤」认成「馆」等，
                # 存图才能在复现时肉眼确认到底是哪一段（2026-12-29）。
                sig = (stage_info.stage, stage_info.seg)
                if sig != last_stage_sig:
                    last_stage_sig = sig
                    try:
                        import cv2

                        x0, y0, x1, y1 = stage_reader.region  # type: ignore[misc]
                        crop = frame[y0:y1, x0:x1]
                        path = (ROOT / "debug" / "stage_trace"
                                / f"{time.strftime('%Y%m%d-%H%M%S')}_{stage_info.stage}_{stage_info.seg}.png")
                        path.parent.mkdir(parents=True, exist_ok=True)
                        cv2.imwrite(str(path), crop)
                        cv2.imwrite(str(path.with_name(path.stem + "_full.jpg")), frame,
                                    [cv2.IMWRITE_JPEG_QUALITY, 85])
                    except Exception as exc:  # 诊断用，失败不影响回放
                        print(f"     [段位] 截图保存失败：{exc}")
            if current is None:
                continue
            gap_now = distance_to_path(current.x, current.y, route["track"])
            worst = max(worst, gap_now)
            elapsed = time.time() - started
            # 起飞检测：录好的路线前几秒就该飞出去（轻功值空/被顶住/弹窗吃按键就起不来）
            signal = handle_takeoff(current, elapsed)
            if signal == "continue":
                continue
            if signal == "break":
                break
            if elapsed - last_log >= 4.0:
                last_log = elapsed
                print(f"  +{elapsed:4.0f}s 横向偏离 {gap_now / UNITS_PER_CHI:5.1f} 尺")
            # 运行中纠偏（航向保持模式）：不再等「偏离 > 阈值」才动，只要朝向差
            # 超过 correct_tol(6°) 就补一次——大轻功每次纵跃会把方向带偏 ±20°，
            # 等偏离到 12 尺才纠已经晚了两三跳（2026-12-14 trace 实测）。
            if args.trace_heading:
                now_trace = heading()
                print(f"      [trace] +{elapsed:4.1f}s 偏离 {gap_now / UNITS_PER_CHI:4.1f} 尺 "
                      f"朝向 {None if now_trace is None else round(now_trace,1)} 采样 {last_heading_samples}")
            if (args.correct and not over_limit and "w" in held_at(timeline, elapsed)
                    and gap_now > args.correct_at):
                now_heading = heading()
                if now_heading is not None:
                    # 读朝向花了 0.3~1 秒：不能拿旧的 elapsed 去算纠偏角和「距下次纵跃」，
                    # 否则会以为自己离下次空格还有 0.3 秒、实际已经错过了（2026-12-25 实测）。
                    elapsed = time.time() - started
                    diff = correction_angle((current.x, current.y), now_heading,
                                            route["track"], elapsed, args.ahead)
                    if diff is not None and abs(diff) > args.correct_tol:
                        if abs(diff) > 40.0:
                            # 大偏角先复核：2026-12-22 实测偏离只有 1~2 尺却报 -52.7°，
                            # 照它转就把航向拐歪了（主人看到的“方向偏了”）。
                            check = stable_heading()
                            if check is None:
                                print(f"     朝向读数不稳（差 {diff:+.1f}°）→ 跳过这次纠偏")
                                diff = None
                            else:
                                delta = abs((check - now_heading + 180.0) % 360.0 - 180.0)
                                if delta > 25.0:
                                    print(f"     朝向读数互相矛盾（{now_heading:.0f}° vs {check:.0f}°，"
                                          f"差 {diff:+.1f}°）→ 跳过这次纠偏")
                                    diff = None
                                else:
                                    elapsed = time.time() - started
                                    diff = correction_angle((current.x, current.y), check,
                                                            route["track"], elapsed, args.ahead)
                                    if diff is not None and abs(diff) <= args.correct_tol:
                                        diff = None
                    if diff is not None and not correction_is_sane(diff, args.correct_max):
                        print(f"     纠偏角 {diff:+.1f}° 超过 {args.correct_max:.0f}° → 判为读数/状态异常，跳过")
                        diff = None
                    if diff is not None and abs(diff) > args.correct_tol:
                        key = "]" if diff > 0 else "["
                        # 只补一半误差 + 冷却，避免一次转飞或连续叠加
                        hold = inject_hold(diff)
                        elapsed = time.time() - started
                        lead = _next_space_lead(timeline, elapsed)
                        # 转视角后要等那次纵跃才真正改方向（不能自己补空格，会打乱节奏）。
                        # 2026-12-26：窗口从 0.6s 放宽到 1.6s——监控一轮（抓屏+坐标+朝向）
                        # 要 0.5~1.2s，常常错过 0.6s 窄窗口；还有最后那次空格之后的纯滑翔段
                        # 没有「下一次纵跃」了（读碑回程 7.75s 滑翔全程 0 次注入），也允许注入。
                        if lead is None:
                            ready = True
                        else:
                            ready = lead <= 1.6
                        if ready and elapsed - last_inject >= args.inject_cooldown:
                            last_inject = elapsed
                            keys.inject(key, hold)
                            lead_txt = "纯滑翔" if lead is None else f"{lead:.2f}s"
                            print(f"     注入纠偏 {key} {hold}ms（差 {diff:+.1f}°，"
                                  f"偏离 {gap_now / UNITS_PER_CHI:.0f} 尺，"
                                  f"距下次纵跃 {lead_txt}）")
            # 倒地检测放最后：is_downed 一次 OCR 要 1~2 秒，放前面会把刚量的 elapsed 拖旧，
            # 纠偏的「下一次空格」时机就全错位了（2026-12-25 喂龟去程 / 读碑回程实测）。
            elapsed = time.time() - started
            if elapsed - last_death_check >= 2.0:
                last_death_check = elapsed
                if is_downed(grab()):
                    aborted_reason = "角色倒地（重伤），回放中止"
                    keys.cancel_play()
                    time.sleep(0.2)
                    break
            # 偏离拉大时与其继续硬纠（很容易蹭到屋顶/山体摔死，2026-11-30 实测），
            # 不如就地降落：剩下的路交给地面避障走过去，慢但不会死。
            if args.land_above > 0 and gap_now > args.land_above and not early_land:
                early_land = True
                print(f"  ⚠ 偏离 {gap_now / UNITS_PER_CHI:.0f} 尺超过 "
                      f"{args.land_above / UNITS_PER_CHI:.0f} 尺 → 停止修正，提前降落，剩下的走路")
                keys.cancel_play()
                time.sleep(0.2)
                # 这里不再自己发明落地动作：主人实测「空格+双击W」会触发大轻功前飞，
                # 反而一路飞到地图边界（2026-12-02）。直接松手，剩下的交给物理/步行。
                keys.release_all()
                break
            if gap_now > args.deviation and not over_limit:
                over_limit = True
                aborted_reason = (
                    f"横向偏航 {gap_now / UNITS_PER_CHI:.0f} 尺"
                    f"超过 {args.deviation / UNITS_PER_CHI:.0f} 尺"
                )
                # 不再中途取消回放：空中松手 = 自由落体摔死（2026-12-16 实测两次）。
                # 停止纠偏，让时间线继续跑完——录制结尾的落地动作会把角色带下来。
                print(f"  ⚠ {aborted_reason} → 停止纠偏，把时间线放完（中途松手会摔死）")
    else:
        # 分段回放（实验）：每段原子执行，段间量一次坐标/朝向并纠偏
        print(f"开始回放（每 {args.segment:.0f} 秒一段，段间纠偏{'开' if args.correct else '关'}）…")
        seg_from = 0.0
        while seg_from < limit:
            seg_to = min(limit, seg_from + args.segment)
            keys.play_range(timeline, seg_from, seg_to)
            # 服务端按顺序执行，客户端只要等到这一段的时间点
            while time.time() - started < seg_to - 0.1:
                time.sleep(0.05)
            elapsed = time.time() - started
            current = read_coords(grab())
            if current is not None:
                gap_now = distance_to_path(current.x, current.y, route["track"])
                worst = max(worst, gap_now)
                want = expected_position(route["track"], elapsed)
                behind = 0.0 if want is None else distance(current.x, current.y, want[0], want[1])
                print(f"  +{elapsed:4.0f}s 横向偏离 {gap_now / UNITS_PER_CHI:5.1f} 尺"
                      f"（进度差 {behind / UNITS_PER_CHI:5.1f} 尺）")
                if gap_now > args.deviation:
                    aborted_reason = (
                        f"横向偏航 {gap_now / UNITS_PER_CHI:.0f} 尺"
                        f"超过 {args.deviation / UNITS_PER_CHI:.0f} 尺"
                    )
                    keys.cancel_play()
                    time.sleep(0.2)
                    if args.land == "vertical":
                        _land_safely(keys, grab, read_coords)
                    else:
                        keys.release_all()
                    break
                # 只在「W 按住、真正在轻功里」的时候纠偏：主人录的路线里有几段是
                # 松开 W 滑行的，滑行中转向不会真正改朝向（要按一次空格才调整），
                # 那种时刻转向会把后续空格的时机和距离搞乱。
                holding_w = "w" in held_at(timeline, elapsed)
                if args.correct and seg_to < route["duration"] - 1.0 and not holding_w:
                    print("     （当前在滑行，跳过纠偏）")
                elif args.correct and seg_to < route["duration"] - 1.0:
                    aim = aim_point(route["track"], elapsed, ahead_seconds=args.ahead)
                    now_heading = heading()
                    if aim is not None and now_heading is not None:
                        want_deg = bearing_between((current.x, current.y), aim)
                        diff = (want_deg - now_heading + 180.0) % 360.0 - 180.0
                        if abs(diff) > args.correct_tol:
                            print(f"     纠偏：目标 {want_deg:.0f}° 当前 {now_heading:.0f}°"
                                  f" 差 {diff:+.1f}° → 转向")
                            align_bearing(want_deg, heading, keys,
                                          tol=args.correct_tol * 0.6, rounds=5, fine=False)
            seg_from = seg_to

    if args.land == "none":
        print("（收尾只松手：落地动作按录制回放，不自己补）")
    elif aborted_reason is None and not early_land:
        # 正常结束（含 --max-seconds 截断）：时间线末尾通常是「松 W 转滑行」，
        # 角色还在空中往前飘，必须补一套垂直下落，否则会飘出去或者直接摔下来。
        # early_land 的分支已经落过地了，别再补一次（地面上按空格会再跳起来）。
        _land_safely(keys, grab, read_coords)
    # 兜底：无论怎么结束都把键松开
    keys.release_all()
    final = read_coords(grab())
    print(f"\n回放结束：{aborted_reason or '按时间线跑完'}")
    print(f"  最大横向偏离 {worst:.0f} 单位（约 {worst / UNITS_PER_CHI:.1f} 尺）")
    rest = None
    if final is not None:
        rest = distance(final.x, final.y, end[1], end[2])
        print(f"  当前离录制终点 {rest:.0f} 单位（约 {rest / UNITS_PER_CHI:.1f} 尺）")

    # 最后一段：走过去（飞不准但走能走准）
    if args.walk_target and (aborted_reason is None or over_limit):
        if rest is not None and rest <= 9000:
            print(f"\n落地后步行到「{args.walk_target}」…")
            walk_result = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "goto_point.py"),
                 "--target", args.walk_target,
                 "--stop-units", "170", "--rounds", str(args.walk_rounds)]
                + (["--via", args.walk_via] if args.walk_via else []),
                cwd=str(ROOT),
            )
            if walk_result.returncode != 0:
                print(f"  步行失败（退出码 {walk_result.returncode}）——这一步没完成，链应该停下")
                return 7
            if over_limit:
                print("  偏离超限但已走到目标 → 按成功处理")
                return 0
        else:
            print("  落地离目标太远（或读不到坐标），不步行")
    return 0 if aborted_reason is None else 6


if __name__ == "__main__":
    raise SystemExit(main())
