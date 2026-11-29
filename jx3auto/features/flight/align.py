"""闭环转向：一步一转，每步量「实际转了多少」，边转边校正键盘速率。

为什么不用开环算毫秒（2026-11-22 实测）：
  同一条「按住 ] 120ms」的命令，实际转了 10~38 度（±50%）。
  任何固定的「度/秒」都算不准，而 deg_to_ms(diff*0.8) 配上偏小的速率常数，
  闭环增益直接超过 1 —— 于是「转过头 → 反向补 → 再转过头」，来回摆。

闭环做法：
  ① 每次最多转 MAX_STEP_DEG，保证不会一下飞到目标背面
  ② 转完立刻量实际角度，用实测值修正该方向键的「度/秒」
  ③ 误差进了 TOL_DEG 就停手
"""

from __future__ import annotations

import time
from typing import Callable

# 起始猜测：实测 120ms ≈ 24 度 → 约 200 度/秒（不同次波动很大，靠②自校正）
DEFAULT_RATE = 200.0
RATE_MIN = 80.0
RATE_MAX = 700.0
# 再短游戏就不认了。2026-11-25 实测本机转向速率会变（200 → 400 度/秒），
# 40ms 一下能转 16~19°，比容差还大，永远在 ±10° 之间摆；降到 22ms 才收得住。
MIN_HOLD_MS = 22
MAX_STEP_DEG = 40.0     # 单步上限，防止一次转过头
TOL_DEG = 8.0           # 差不多正对就开工，飞的过程中偏一点没关系
MAX_ROUNDS = 10
SETTLE_S = 0.55         # 按键后等角色转停

# 精细档：键盘最小步进实测 7~15°（40ms 一次也会转这么多），
# 所以误差进到这个范围内改用 Interception 右键拖动——1 像素约 0.07°，分辨率够到 ±2°。
FINE_ANGLE = 15.0
FINE_SETTLE_S = 0.45
DEFAULT_PX_PER_DEG = 13.0      # 实测 11~16 像素/度
PX_PER_DEG_MIN = 4.0
PX_PER_DEG_MAX = 40.0
MAX_FINE_PIXELS = 400


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


class Turner:
    """把「要转多少度」翻译成「按住哪个键多久」，并用实测结果自校正。

    误差小到 15° 以内时改用鼠标右键拖动微调：键盘一次最少也转 7~15°，
    拖动 1 像素约 0.07°，才收得住最后那几度。
    """

    def __init__(self, rate: float = DEFAULT_RATE) -> None:
        self.rate = {"[": rate, "]": rate}
        self.px_per_deg = DEFAULT_PX_PER_DEG

    def command(self, diff: float) -> tuple[str, int]:
        """diff>0 向右（]），diff<0 向左（[）。返回 (键, 毫秒)。"""
        key = "]" if diff > 0 else "["
        want = min(abs(diff), MAX_STEP_DEG)
        hold = int(round(want / self.rate[key] * 1000.0))
        return key, max(MIN_HOLD_MS, hold)

    def learn(self, key: str, hold_ms: int, actual_deg: float) -> None:
        """用本步实测角度修正该键的速率（滑动平均，抗单次噪声）。"""
        if hold_ms <= 0:
            return
        measured = abs(actual_deg) / (hold_ms / 1000.0)
        if RATE_MIN <= measured <= RATE_MAX:
            self.rate[key] = round(0.5 * self.rate[key] + 0.5 * measured, 1)

    def fine_command(self, diff: float) -> int | None:
        """误差小的时候给出拖动像素（正向右）。太小转不动就返回 None。"""
        pixels = int(round(diff * self.px_per_deg))
        if pixels == 0:
            pixels = 1 if diff > 0 else -1
        pixels = max(-MAX_FINE_PIXELS, min(MAX_FINE_PIXELS, pixels))
        if abs(pixels) < 2 and abs(diff) > 0.3:
            pixels = 2 if diff > 0 else -2
        return pixels

    def learn_fine(self, pixels: int, actual_deg: float) -> None:
        """按实测修正「像素/度」。

        只用 30 像素以上、转了 1 度以上的样本：实测小拖动（80px 量级）的
        读数噪声能到 ±5°，会把增益带偏（同一轮里量出 9.6 和 25 像素/度）。
        """
        if abs(pixels) < 30 or abs(actual_deg) < 1.0:
            return
        per_pixel = abs(actual_deg) / abs(pixels)
        measured = 1.0 / per_pixel
        if PX_PER_DEG_MIN <= measured <= PX_PER_DEG_MAX:
            self.px_per_deg = round(0.5 * self.px_per_deg + 0.5 * measured, 2)


def align_bearing(
    bearing: float,
    heading_fn: Callable[[], float | None],
    keys,
    *,
    tol: float = TOL_DEG,
    rounds: int = MAX_ROUNDS,
    settle: float = SETTLE_S,
    turner: Turner | None = None,
    fine: bool = True,
    log: Callable[[str], None] = print,
) -> tuple[bool, float | None, list[dict]]:
    """把朝向转到 bearing。返回 (是否到位, 最后误差, 每步记录)。

    fine=True 且 keys 支持 turn() 时，误差进入 FINE_ANGLE 以内会切到鼠标拖动微调。
    """
    turner = turner or Turner()
    history: list[dict] = []
    last_diff: float | None = None
    silent_steps = 0
    use_fine = fine and hasattr(keys, "turn")

    for index in range(1, rounds + 1):
        heading = heading_fn()
        if heading is None:
            log(f"    第 {index} 步：读不到朝向，重试")
            time.sleep(0.15)
            continue
        diff = normalize(bearing - heading)
        last_diff = diff
        if abs(diff) <= tol:
            log(f"    对齐完成：朝向 {heading:.0f} 目标 {bearing:.0f} 差 {diff:+.1f}°")
            return True, diff, history

        if use_fine and abs(diff) <= FINE_ANGLE:
            pixels = turner.fine_command(diff)
            keys.turn(pixels)
            time.sleep(FINE_SETTLE_S)
            after = heading_fn()
            if after is None:
                log(f"    第 {index} 步：拖动后读不到朝向（{pixels}px）")
                continue
            actual = normalize(after - heading)
            turner.learn_fine(pixels, actual)
            history.append({"step": index, "before": round(heading, 1), "diff": round(diff, 1),
                            "drag": pixels, "actual": round(actual, 1)})
            log(
                f"    第 {index} 步：差 {diff:+6.1f}° → 拖 {pixels:+4d}px → 实测 {actual:+6.1f}°"
                f"（{turner.px_per_deg:.1f} 像素/度）"
            )
            if abs(actual) < 0.15 and abs(diff) > 1.0:
                silent_steps += 1
                if silent_steps >= 3:
                    log("    拖动三点都没反应，回到键盘档")
                    use_fine = False
                    silent_steps = 0
            else:
                silent_steps = 0
            continue

        key, hold = turner.command(diff)
        keys.press(key, hold_ms=hold)
        time.sleep(settle)
        after = heading_fn()
        if after is None:
            log(f"    第 {index} 步：转后读不到朝向（{key} {hold}ms）")
            continue
        actual = normalize(after - heading)
        turner.learn(key, hold, actual)
        history.append({"step": index, "before": round(heading, 1), "diff": round(diff, 1),
                        "key": key, "hold_ms": hold, "actual": round(actual, 1)})
        log(
            f"    第 {index} 步：差 {diff:+6.1f}° → {key} {hold:3d}ms → 实测 {actual:+6.1f}°"
            f"（{turner.rate[key]:.0f}°/秒）"
        )
        # 命令了却几乎没动：多半是按键没生效（没前台/被拦），别白转 10 次
        if abs(actual) < 2.0:
            silent_steps += 1
            if silent_steps >= 2:
                log("    连续两步没转动，先停下（检查按键服务和游戏前台）")
                return False, last_diff, history
        else:
            silent_steps = 0

    return False, last_diff, history
