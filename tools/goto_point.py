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
from jx3auto.features.flight.coords import read_coords_robust  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for  # noqa: E402
from jx3auto.features.flight.targets import load as load_targets  # noqa: E402

UNITS_PER_SECOND = 313.0   # 步行速度（实测 302~324）
UNITS_PER_CHI = 65.0       # 1 尺 ≈ 65 坐标单位（两点交叉验证：409/6.3=64.9、1364/21=65.0）
STOP_UNITS = 190.0         # 约 3 尺，进交互范围
TURN_THRESHOLD = 15.0      # 偏差超过这个角度就先转
MAX_WALK = 1.2             # 单次最多走这么久，避免冲过头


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

    def walk_to(goal_x: float, goal_y: float, rounds: int, stop_units: float,
                label: str, interact: bool = True) -> int:
        """朝一个点走；返回 0=到了、3=轮次尽、4=倒地。"""
        prev_xy: tuple[int, int] | None = None
        stuck = 0
        escape_count = 0
        # 采样失败不计回合：截屏坐标通道约 5% 读不到，飞行后更多。
        # 所以用「有效回合」计步，另外给采样总次数一个上限防止死循环。
        round_index = 0
        attempts = 0
        max_attempts = rounds * 4

        while round_index < rounds and attempts < max_attempts:
            attempts += 1
            # 先确认人还站着：倒地时坐标照样能读，但按什么都不会动
            if is_downed(grab()):
                print("角色倒地（重伤），先原地疗伤再来")
                return 4
            here = coords()
            if here is None:
                print(f"  读不到坐标，重试（第 {attempts} 次采样）")
                time.sleep(0.1)
                continue
            round_index += 1
            dx, dy = goal_x - here.x, goal_y - here.y
            dh = math.hypot(dx, dy)
            # 罗盘方位 = 90 - 世界角（镜像映射）：实测 朝北 → dy>0、朝东 → dx>0
            bearing = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
            now_heading = heading()
            diff = None if now_heading is None else normalize(bearing - now_heading)
            print(
                f"  第 {round_index} 轮：距离 {dh:.0f} 单位（约 {dh / 63:.1f} 尺）"
                f" 目标方位 {bearing:.0f}"
                + ("" if diff is None else f" 朝向 {now_heading:.0f} 差 {diff:+.0f}")
            )

            if dh <= stop_units:
                print("已进入交互范围")
                if interact and not args.no_interact:
                    keys.press(args.key, hold_ms=60)
                    print(f"已按 {args.key}")
                return 0

            if diff is not None and abs(diff) > TURN_THRESHOLD:
                align_bearing(bearing, heading, keys, tol=TURN_THRESHOLD, rounds=4)
                continue

            # 卡住判定：看坐标有没有变化，而不是看距离
            moved = 0.0
            if prev_xy is not None:
                moved = math.hypot(here.x - prev_xy[0], here.y - prev_xy[1])
            prev_xy = (here.x, here.y)
            if moved < 12 and round_index > 1:
                stuck += 1
            else:
                stuck = 0

            if stuck >= 1:
                escape_count += 1
                # 先试跳跃：低矮的台阶、杂物堆都能「按住 W + 空格」跳过去
                # （主人 2026-11-29 实测，柒柒旁边那堆箱子就属于这种）
                if escape_count % 4 in (1, 2):
                    print(f"     撞住了（位移 {moved:.0f}）→ 按住 W 跳一下")
                    keys.key_down("w")
                    time.sleep(0.15)
                    keys.press("space", 60)
                    time.sleep(0.55)
                    keys.key_up("w")
                elif escape_count % 4 == 3:
                    print(f"     还挡着 → 退一步再找角度")
                    keys.key_down("s")
                    time.sleep(0.7)
                    keys.key_up("s")
                else:
                    sign = 1 if escape_count % 8 else -1
                    print(f"     还挡着 → 侧移 {sign * 55:+d} 度绕开")
                    keys.turn_key(turn_key_for(sign * 55), deg_to_ms(55))
                    time.sleep(0.3)
                    keys.key_down("w")
                    time.sleep(1.0)
                    keys.key_up("w")
                if stuck >= 3:
                    print("     连续卡住，重新对准目标")
                    stuck = 0
                time.sleep(0.35)
                continue

            walk = min(MAX_WALK, max(0.15, (dh - stop_units) / UNITS_PER_SECOND))
            keys.key_down("w")
            time.sleep(walk)
            keys.key_up("w")
            time.sleep(0.3)

        print(f"「{label}」轮次用尽，可能还没到")
        return 3

    print(f"目标「{args.target}」({tx:.0f}, {ty:.0f})，进 {args.stop_units:.0f} 单位内按 {args.key}")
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
