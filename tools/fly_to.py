"""一级轻功飞到目标点（短距离）。

流程：地面转向对齐（闭环）→ 起飞 → 直线飞（按空格维持高度）→ 提前 LAND_AT 松 W 降落 →
落地后调用 goto_point 走完剩余几步。

对齐为什么是闭环（2026-11-22 修）：
  同一条「按住 ] 120ms」实测转了 10~38 度（±50%），开环按 170 度/秒 算毫秒会转一倍，
  配上 0.8 的系数直接让闭环增益 >1，于是原地来回摆、永远对不上。
  现在交给 align.align_bearing：一次最多转 40 度，量完再补，边转边学速率。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.align import align_bearing  # noqa: E402
from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.flight.coords import CoordTracker  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.targets import load as load_targets  # noqa: E402

UNITS_PER_CHI = 65.0
SPACE_GAP = 0.85        # 一级里维持高度的空格间隔
# 滑翔速度实测（2026-11-22 飞行中连续读数）：一级约 1250 单位/秒 = 19 尺/秒
GLIDE_UNITS_PER_SECOND = 1250.0
# 二级平飞快得多，估算飞行时长要用更大的速度，别让时间上限把远程航线砍断
TIER2_UNITS_PER_SECOND = 2200.0
# 二级降落后留多久做降落动作（T4→Shift→T5 要几秒）
DESCEND_SECONDS = 10.0
# 起飞后先专心爬升：这段时间不追距离，先把高度拿到手（实测直接贴地飞会撞山）
CLIMB_SECONDS = 6.0
CLIMB_GAIN_METERS = 40.0
# 起手序列播放期间保持静默（别插按键打乱节奏）
TAKEOFF_SETTLE = 2.6
# 大轻功有时长，飞完落地后最多再起几次（flight_fly 用的是 4 次）
MAX_LAUNCHES = 4
# 起飞后等段位出现的宽限时间（这段时间不做任何距离/段位判定）
TAKEOFF_GRACE = 4.0
# 落地后离目标超过这个距离就不再步行（实测步行一轮约 15~20 尺，追几百尺没意义）
WALK_MAX_UNITS = 9000.0
# 松手线不能写死：松手后还会按当前速度滑行一段（实测 1~1.6 秒），
# 而报出来的距离又比真实值滞后约 0.45 秒（HUD 约 0.36 秒刷新 + 截图识别）。
# 两者都跟速度成正比，所以松手线 = 速度 × (滑行 + 滞后)。
COAST_SECONDS = 1.0
READ_LAG_SECONDS = 0.45
LAND_AT_MIN = 900.0
# 松手线不能超过起飞距离的这个比例：否则短程（40~50 尺）还没滑起来就该落地了
LAND_AT_CAP_RATIO = 0.6
# 距离反而变大这么多 → 已经飞过或方向偏了，立刻松手，别再往前冲
OVERSHOOT_UNITS = 800.0
# 连续读不到坐标的容忍次数，超了就安全落地（宁可走，不可瞎飞）
BLIND_LIMIT = 5
ALIGN_TOL = 3.0   # 有拖动微调档了，可以把容差收紧到 3 度
# 单次读数跳这么多就当成 OCR 粘位（走路最多 300 单位/秒，飞行也不过千级）
MAX_JUMP_UNITS = 5000.0


def landing_line(speed: float | None, start_distance: float | None = None) -> float:
    """按接近速度算出「该在报告距离剩多少时松手」。速度未知时退回保守下限。"""
    if not speed or speed < 200.0:
        line = LAND_AT_MIN
    else:
        line = max(LAND_AT_MIN, speed * (COAST_SECONDS + READ_LAG_SECONDS))
    if start_distance:
        line = min(line, max(LAND_AT_MIN, start_distance * LAND_AT_CAP_RATIO))
    return line


def should_release(
    dh: float,
    speed: float | None,
    lead: float = 0.0,
    start_distance: float | None = None,
) -> bool:
    """到了松手线没有。lead 用于手工再提前一点（秒），默认 0。"""
    return dh <= landing_line(speed, start_distance) + max(0.0, speed or 0.0) * lead


def flight_budget(distance: float, seconds: float, speed: float = GLIDE_UNITS_PER_SECOND) -> float:
    """飞行时间上限。

    2026-11-22 教训：坐标一丢，循环里没人踩刹车，W 一直按着就飞到摔死。
    所以时长按「这段距离大概要飞多久」估，再留 1.5 倍余量，绝不无限飞。
    """
    return min(seconds, distance / max(speed, 1.0) * 1.5 + 2.5)


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def _fly_tier1(keys, here, tx: float, ty: float, start_distance: float, args) -> None:
    """一级四段滑翔：松 W 就落地，简单直接。"""
    keys.takeoff(tier=1)
    budget = flight_budget(start_distance, args.seconds)
    print(f"起飞（一级四段），滑翔飞向目标…（本次最多飞 {budget:.1f} 秒）")
    deadline = time.time() + budget
    last_t: float | None = None
    last_dist: float | None = None
    blind = 0
    try:
        while time.time() < deadline:
            started = time.time()
            coord = here()
            latency = time.time() - started
            if coord is None:
                blind += 1
                # 坐标丢了就别继续按 W 硬飞——2026-11-22 就是这样一路飞到摔死
                if blind >= BLIND_LIMIT:
                    print("连续读不到坐标，立刻松 W 落地（宁可走，不可瞎飞）")
                    keys.key_up("w")
                    break
                time.sleep(0.15)
                continue
            blind = 0
            dh = math.hypot(tx - coord.x, ty - coord.y)
            now = time.time()
            speed = None
            if last_t is not None and last_dist is not None and now - last_t > 1e-3:
                speed = (last_dist - dh) / (now - last_t)   # 接近速度（单位/秒）
            previous = last_dist
            last_t, last_dist = now, dh
            print(
                f"  距离 {dh / UNITS_PER_CHI:5.1f} 尺 · 高度 {coord.z / 1000:.0f}"
                f" · 读数延迟 {latency * 1000:.0f}ms"
                + ("" if speed is None else f" · 接近速度 {speed:.0f} 单位/秒")
            )
            if previous is not None and dh > previous + OVERSHOOT_UNITS:
                print(f"距离反而变大（{previous:.0f} → {dh:.0f}），已经飞过或偏航，松 W 落地")
                keys.key_up("w")
                break
            if should_release(dh, speed, lead=args.lead, start_distance=start_distance):
                print(
                    f"到松手线（剩 {dh / UNITS_PER_CHI:.1f} 尺"
                    + ("" if speed is None else f"，接近速度 {speed:.0f} 单位/秒")
                    + f"，松手线 {landing_line(speed):.0f}），松 W 落地"
                )
                keys.key_up("w")
                break
            time.sleep(0.12)
        else:
            print("飞行时间到上限，松 W 落地")
    finally:
        keys.key_up("w")


def _fly_tier2(keys, grab, here, tx: float, ty: float, start_distance: float, args,
               start_z: float | None = None) -> str:
    """二级鹤意平飞：靠段位维持平飞，到目标附近按段位降落。

    和一级最大的不同：**降落期间不能松 W**（松了=退出轻功，人直接掉下去），
    只能走 T4→Shift→T5 让游戏自己大幅降落。
    """
    from jx3auto.features.flight.cruise import LANDED_GAP, Tier2Pilot
    from jx3auto.features.flight.stage import StageReader

    stage_region = (1140, 392, 1560, 445)
    stage_dir = ROOT / "templates" / "flight" / "stage"
    try:
        from jx3auto.core.config import load_config
        from jx3auto.core.run import project_root

        cfg = load_config(project_root() / "config.yaml").get("flight", {}) or {}
        if cfg.get("stage_region"):
            stage_region = tuple(int(v) for v in cfg["stage_region"])
        if cfg.get("stage_templates"):
            stage_dir = ROOT / str(cfg["stage_templates"])
    except Exception as error:  # noqa: BLE001 - 配置读不到就用上面的默认值
        print(f"   （读配置失败，用默认段位区域：{error}）")

    reader = StageReader(stage_dir, region=stage_region, allow_ocr=True, ocr_scale=6.0)
    pilot = Tier2Pilot(keys, log=print)

    # 用完整起手序列（双击 W → 纵跃三段 → Shift 进二级 → 二段 → 平飞）。
    # 2026-11-24 实测：交给「读段位再补按键」的反馈式爬升根本追不上游戏节奏，
    # 角色会在地面反复起跳（段位推进周期比我们 截图+识别 的循环还短）。
    # 一次性序列反而稳——一级一直是这么飞的。
    keys.takeoff(tier=2)
    budget = flight_budget(start_distance, args.seconds, speed=TIER2_UNITS_PER_SECOND)
    print(f"起飞（二级平飞），滑翔飞向目标…（本次最多飞 {budget:.1f} 秒）")
    deadline = time.time() + budget
    # 起手序列要连按 7 下（约 2 秒），这期间任何额外按键都会打乱节奏
    time.sleep(TAKEOFF_SETTLE)
    takeoff_at = time.time()   # 宽限期从序列播完之后才算，否则只剩一半
    climb_deadline = takeoff_at + CLIMB_SECONDS
    climbing = True
    descending = False
    launches = 1
    reason = "时间到"
    seen_stage = False
    gone_since: float | None = None
    last_t: float | None = None
    last_dist: float | None = None
    blind = 0

    # ---- 阶段一：爬升 / 平飞 ----
    while time.time() < deadline:
        frame = grab()
        info = reader.read(frame)
        stage, seg = int(info.stage), int(info.seg)
        now = time.time()

        if stage:
            seen_stage = True
            gone_since = None
        elif not seen_stage:
            # 起飞动作要 1~2 秒才把段位打出来。这段宽限期里绝不能叫 pilot.cruise()：
            # stage==0 会让它返回 land，刚起飞 0.2 秒就被判「落地」并松 W，
            # 人直接掉下去撞山（2026-11-24 首飞就是这么栽的）。
            if now - takeoff_at > TAKEOFF_GRACE:
                reason = f"起飞没成功（{TAKEOFF_GRACE:.0f} 秒内没看到段位）"
                break
            time.sleep(0.1)
            continue
        else:
            gone_since = gone_since or now
            if now - gone_since >= LANDED_GAP:
                # 大轻功本身有时长，飞完会落地。离目标还远就再来一次（最多 MAX_LAUNCHES 次），
                # 已经到松手线附近就直接转降落——这是 flight_fly 验证过的节奏。
                if last_dist is not None and should_release(
                    last_dist, None, lead=args.lead, start_distance=start_distance
                ):
                    print(f"落地了，但已经到松手线附近（剩 {last_dist / UNITS_PER_CHI:.0f} 尺）→ 降落")
                    descending = True
                    break
                if launches >= MAX_LAUNCHES:
                    reason = f"连续起飞 {launches} 次仍没飞到"
                    break
                launches += 1
                print(f"大轻功结束（第 {launches - 1} 段），离目标还远 → 再起一次")
                keys.takeoff(tier=2)
                time.sleep(TAKEOFF_SETTLE)
                takeoff_at = time.time()
                climb_deadline = takeoff_at + CLIMB_SECONDS
                climbing = True
                seen_stage = False
                gone_since = None
                last_t = last_dist = None
                continue

        coord = here(frame)
        if coord is None:
            blind += 1
            if blind >= BLIND_LIMIT:
                print("连续读不到坐标 → 开始降落（二级不能直接松 W）")
                descending = True
                break
            time.sleep(0.1)
            continue
        blind = 0
        dh = math.hypot(tx - coord.x, ty - coord.y)
        speed = None
        if last_t is not None and last_dist is not None and now - last_t > 1e-3:
            speed = (last_dist - dh) / (now - last_t)
        previous = last_dist
        last_t, last_dist = now, dh
        if climbing:
            gain = None if start_z is None else (coord.z - start_z) / 1000.0
            if gain is not None and gain >= CLIMB_GAIN_METERS:
                climbing = False
                print(f"爬升到位（+{gain:.0f} 米），开始巡航")
            elif now >= climb_deadline:
                climbing = False
                print(f"爬升阶段时间到（+{0 if gain is None else gain:.0f} 米），开始巡航")
        print(
            f"  距离 {dh / UNITS_PER_CHI:5.1f} 尺 · 高度 {coord.z / 1000:.0f}"
            f" · 段位 {stage}-{seg}"
            + (" · 爬升中" if climbing else "")
            + ("" if speed is None else f" · 接近速度 {speed:.0f} 单位/秒")
        )
        if not climbing and previous is not None and dh > previous + OVERSHOOT_UNITS:
            print(f"距离反而变大（{previous:.0f} → {dh:.0f}）→ 开始降落")
            descending = True
            break
        if not climbing and should_release(dh, speed, lead=args.lead, start_distance=start_distance):
            print(f"到松手线（剩 {dh / UNITS_PER_CHI:.1f} 尺）→ 按段位降落")
            descending = True
            break

        # update 内部先做去抖，再返回 plane/recover/climb/wait：
        # 落地靠上面「段位持续为零」判断，不按段位反推（疾跑纵跃 stage 3 是正常过渡）
        pilot.update(stage, seg, now)
        time.sleep(0.05)
    else:
        print("飞行时间到上限 → 开始降落")
        descending = True

    # ---- 阶段二：降落（走到这里无论是正常到点还是兜底，都必须按段位降落）----
    if not descending and reason != "时间到":
        # 落地或起飞失败：没有在空中，直接收尾
        keys.key_up("w")
        print(f"结束：{reason}")
        return reason

    print("开始按段位降落（T4→Shift→T5，全程保持 W）…")
    descend_deadline = time.time() + DESCEND_SECONDS
    gone_since = None
    while time.time() < descend_deadline:
        frame = grab()
        info = reader.read(frame)
        stage, seg = int(info.stage), int(info.seg)
        now = time.time()
        if stage == 0:
            gone_since = gone_since or now
            if now - gone_since >= LANDED_GAP:
                reason = "已落地"
                break
        else:
            gone_since = None
        pilot.update(stage, seg, now, descending=True)
        time.sleep(0.06)
    else:
        reason = "降落超时（还悬着）"

    keys.key_up("w")
    print(f"结束：{reason}（空格 {pilot.presses} 次 · Shift {pilot.shifts} 次）")
    return reason


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", help="目标点名字（来自 data/quest_targets.json）")
    parser.add_argument("--x", type=float, help="直接给坐标 x（和 --y 一起用，便于做短距离安全验证）")
    parser.add_argument("--y", type=float, help="直接给坐标 y")
    parser.add_argument("--seconds", type=float, default=25.0)
    parser.add_argument(
        "--tier",
        type=int,
        choices=(1, 2),
        default=1,
        help="1 = 一级四段滑翔（短距离、松 W 即落地）；2 = 二级鹤意平飞（长距离、必须按段位降落）",
    )
    parser.add_argument("--align-only", action="store_true", help="只做地面转向对齐，不起飞")
    parser.add_argument("--align-rounds", type=int, default=12)
    parser.add_argument("--no-interact", action="store_true", help="走到位后不按 F（测试用，免得弹面板）")
    parser.add_argument(
        "--lead",
        type=float,
        default=0.0,
        help="额外提前松 W 的秒数（按接近速度折算），默认 0：松手线已经按实测标定过",
    )
    args = parser.parse_args()

    compass = json.loads((ROOT / "models" / "compass.json").read_text(encoding="utf-8"))
    arrow_offset = float(compass["arrow_offset"])
    if args.x is not None and args.y is not None:
        tx, ty = float(args.x), float(args.y)
        label = f"({tx:.0f}, {ty:.0f})"
    else:
        if not args.target:
            print("要么给 --target，要么同时给 --x/--y")
            return 1
        target = load_targets().get("targets", {}).get(args.target)
        if not target:
            print("目标点表里没有:", args.target)
            return 1
        tx, ty = float(target["x"]), float(target["y"])
        label = args.target
    # 走到位后的交互也按这个标签找目标点；直接给坐标时不做交互
    walk_target = args.target if args.target else None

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
    tracker = CoordTracker()
    # 最近一次可信坐标 + 跳变剔除的状态（跳变必须能「重新锚定」，否则会永久锁死）
    seen = {"accepted": None, "pending": None, "count": 0, "blind_since": None}

    def grab():
        ensure_foreground(info.hwnd, timeout_s=0.6)
        return grab_window(info)

    def here(frame=None):
        got = tracker.feed(lambda: frame if frame is not None else grab())
        if got is None:
            return None
        now = time.time()
        accepted = seen["accepted"]
        if accepted is not None:
            gap = math.hypot(got.x - accepted[0], got.y - accepted[1])
            if gap > MAX_JUMP_UNITS:
                point = (round(got.x), round(got.y))
                seen["count"] = seen["count"] + 1 if seen["pending"] == point else 1
                seen["pending"] = point
                blind = seen["blind_since"]
                # 同一个远点连读两次，或者已经瞎了 1.5 秒以上 → 那是真的飞到那儿了
                if seen["count"] >= 2 or (blind is not None and now - blind > 1.5):
                    print(f"    重新锚定坐标 ({point[0]},{point[1]})")
                    seen.update(accepted=(got.x, got.y), pending=None, count=0, blind_since=None)
                    return got
                print(f"    坐标跳变过大（{got.x:.0f},{got.y:.0f}），先不用")
                if blind is None:
                    seen["blind_since"] = now
                return None
        seen.update(accepted=(got.x, got.y), pending=None, count=0, blind_since=None)
        return got

    def heading():
        vals = []
        for _ in range(3):
            got = heading_reader.angle(grab(), max_jump=180.0)
            if got is not None:
                vals.append(got)
            time.sleep(0.04)
        if not vals:
            return None
        vals.sort()
        return (vals[len(vals) // 2] + arrow_offset) % 360.0

    # --- 地面转向对齐（闭环）---
    print("转向对齐目标…")
    coord = None
    for _ in range(6):
        coord = here()
        if coord is not None:
            break
        time.sleep(0.2)
    if coord is None:
        print("读不到坐标，先确认「当前位置」显示开着")
        return 3
    dx, dy = tx - coord.x, ty - coord.y
    bearing = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
    start_distance = math.hypot(dx, dy)
    start_z = coord.z
    print(f"  目标方位 {bearing:.0f}° 距离 {start_distance / UNITS_PER_CHI:.0f} 尺")
    aligned, diff, _history = align_bearing(
        bearing, heading, keys, tol=ALIGN_TOL, rounds=args.align_rounds
    )
    if args.align_only:
        print("对齐结果：", "到位" if aligned else f"没到位（差 {diff:+.1f}°）")
        return 0 if aligned else 4

    # --- 起飞 + 直线飞 ---
    if args.tier == 2:
        _fly_tier2(keys, grab, here, tx, ty, start_distance, args, start_z=start_z)
    else:
        _fly_tier1(keys, here, tx, ty, start_distance, args)

    # --- 落地后走完剩余 ---
    time.sleep(1.5)
    landed = here()
    rest = None
    if landed is not None:
        rest = math.hypot(tx - landed.x, ty - landed.y)
        print(f"落地位置：离目标 {rest:.0f} 单位（约 {rest / UNITS_PER_CHI:.1f} 尺）")
    if walk_target is None:
        print("（直接给坐标的测试飞行，落地后不做交互）")
        return 0
    if rest is not None and rest > WALK_MAX_UNITS:
        # 飞行没到位（撞地形、起飞失败…），别让步行去追几百尺——走不到还乱转
        print(f"落地离目标还有 {rest / UNITS_PER_CHI:.0f} 尺，超出步行范围，先不走")
        return 0
    print("交给 goto_point 走完剩余距离…")
    # 回合数给足：实测落地常剩 15~20 尺，轮次里还会花几轮在对齐和绕障上
    walk_cmd = [
        sys.executable, str(ROOT / "tools" / "goto_point.py"), "--target", walk_target,
        "--stop-units", "130", "--rounds", "16",
    ]
    if args.no_interact:
        walk_cmd.append("--no-interact")
    subprocess.run(walk_cmd, cwd=str(ROOT))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
