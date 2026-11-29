"""转向标定探针：把「转不准」拆成可测的几个量。

它只做观测，不做导航决策：
  ① 箭头读数稳定性——同一姿势连拍 10 帧，看角度散差
  ② 坐标读数稳定性——连读 5 次坐标
  ③ 键盘转向速率——按住 [ / ] 若干毫秒，测实际转了多少度、方向对不对
  ④ max_jump 冻结——用带 65° 跳变保护的读数器对比「真实值」，确认大角度转身后被冻住
  ⑤ 鼠标右键拖动速率——Interception 拖动若干像素转了多少度
结果打印成表，并存 debug/align_probe.json，方便之后复测对比。

用法（游戏已在世界、按键服务已起）：
  python tools/align_probe.py
  python tools/align_probe.py --observe-only   # 只测 ①②，不按键
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.arrow_heading import MinimapHeading  # noqa: E402
from jx3auto.features.flight.coords import CoordTracker  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402

OUT = ROOT / "debug" / "align_probe.json"
SETTLE_S = 0.55          # 按键后等角色转停
OBSERVE_FRAMES = 10


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--observe-only", action="store_true", help="只读箭头和坐标，不按键")
    parser.add_argument("--holds", default="120,250,400", help="键盘按住毫秒数，逗号分隔")
    parser.add_argument("--drags", default="200,400", help="鼠标拖动像素，逗号分隔")
    parser.add_argument("--repeat", type=int, default=3, help="每个组合重复几次（看离散度）")
    parser.add_argument("--settle", type=float, default=0.9, help="按键后等多久再读数（秒）")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("没找到游戏窗口（游戏没开？）")
        return 2
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    keys = KeyClient()
    if not args.observe_only and not keys.ping():
        print("按键服务无响应，先 python tools/keyserver_ctl.py start")
        return 3

    def grab():
        # 每次抓屏前都确认游戏在前台：不然抓到的是别的窗口，
        # 掩码还可能凑巧匹配到黄色块，读出一个「稳定但完全不对」的角度
        ensure_foreground(info.hwnd, timeout_s=0.8)
        return grab_window(info)

    reader_fresh = lambda: MinimapHeading()  # noqa: E731 - 每帧新实例：不带跳变保护
    reader_guarded = MinimapHeading()        # 带 65° 保护，会和 fly_to 一样被冻住
    tracker = CoordTracker()
    report: dict = {}

    def angles(count: int, *, use_guard: bool = False) -> list[float]:
        fresh = reader_fresh()
        got: list[float] = []
        for _ in range(count):
            frame = grab()
            value = reader_guarded.angle(frame, max_jump=65.0) if use_guard else fresh.angle(frame, max_jump=180.0)
            if value is not None:
                got.append(value)
            time.sleep(0.06)
        return got

    def heading(use_guard: bool = False) -> float | None:
        got = angles(5, use_guard=use_guard)
        return statistics.median(got) if got else None

    # ① 箭头读数稳定性
    print("① 箭头读数稳定性（连拍", OBSERVE_FRAMES, "帧）…")
    samples = angles(OBSERVE_FRAMES)
    if not samples:
        print("  读不到箭头，先确认小地图没被挡、界面缩放没变")
        return 4
    spread = max(samples) - min(samples)
    print(f"  {[round(v, 1) for v in samples]}")
    print(f"  中位 {statistics.median(samples):.1f}° 散差 {spread:.1f}°")
    report["heading_samples"] = [round(v, 2) for v in samples]
    report["heading_spread"] = round(spread, 2)

    # ② 坐标读数稳定性
    print("② 坐标读数稳定性…")
    coords = []
    for _ in range(5):
        got = tracker.feed(grab)
        if got is not None:
            coords.append((got.x, got.y, got.z))
        time.sleep(0.08)
    print("  ", coords)
    if len(coords) >= 2:
        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        print(f"  x 极差 {max(xs) - min(xs)} · y 极差 {max(ys) - min(ys)}（静止时应为 0~几十）")
        report["coords"] = coords

    if args.observe_only:
        OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print("已写入", OUT)
        return 0

    # ③ 键盘转向速率
    print(f"③ 键盘转向速率（每组重复 {args.repeat} 次，按键后等 {args.settle}s）…")
    keyboard: list[dict] = []
    for key in ["[", "]"]:
        for hold in [int(v) for v in args.holds.split(",")]:
            deltas: list[float] = []
            for _ in range(args.repeat):
                before = heading()
                if before is None:
                    continue
                keys.press(key, hold_ms=hold)
                time.sleep(args.settle)
                after = heading()
                if after is None:
                    continue
                deltas.append(normalize(after - before))
                time.sleep(0.25)
            if not deltas:
                continue
            median = statistics.median(deltas)
            print(
                f"  按 {key} {hold:4d}ms → "
                + " ".join(f"{d:+7.1f}°" for d in deltas)
                + f"   中位 {median:+7.1f}° （{median / (hold / 1000.0):+7.1f}°/秒）"
            )
            keyboard.append(
                {
                    "key": key,
                    "hold_ms": hold,
                    "deltas": [round(d, 2) for d in deltas],
                    "median": round(median, 2),
                    "rate": round(median / (hold / 1000.0), 1),
                }
            )
    report["keyboard"] = keyboard

    # ④ max_jump 冻结：大角度转身后，带保护的读数器是否还停在旧值
    print("④ max_jump 冻结测试（=fly_to 用的读数方式）…")
    guarded_before = reader_guarded.angle(grab(), max_jump=65.0)
    true_before = heading()
    keys.press("]", hold_ms=450)
    time.sleep(SETTLE_S)
    frozen = reader_guarded.angle(grab(), max_jump=65.0)
    true_after = heading()
    print(f"  转身前 保护读数 {guarded_before} 真实 {None if true_before is None else round(true_before, 1)}")
    print(f"  转身后 保护读数 {frozen} 真实 {None if true_after is None else round(true_after, 1)}")
    if true_before is not None and true_after is not None:
        real_delta = normalize(true_after - true_before)
        guard_delta = None if (frozen is None or guarded_before is None) else normalize(frozen - guarded_before)
        print(f"  真实转了 {real_delta:+.1f}° · 保护读数只认到 {guard_delta if guard_delta is None else round(guard_delta, 1)}°")
        report["guard_freeze"] = {
            "true_delta": round(real_delta, 2),
            "guard_delta": None if guard_delta is None else round(guard_delta, 2),
        }

    # ⑤ 鼠标右键拖动速率
    print("⑤ 鼠标拖动速率…")
    drags: list[dict] = []
    for pixels in [int(v) for v in args.drags.split(",")]:
        for sign in (1, -1):
            before = heading()
            if before is None:
                continue
            keys.turn(sign * pixels)
            time.sleep(args.settle)
            after = heading()
            if after is None:
                continue
            delta = normalize(after - before)
            print(f"  拖 {sign * pixels:+5d}px → 转 {delta:+7.1f}° （{delta / (sign * pixels):+6.3f} 度/像素）")
            drags.append({"pixels": sign * pixels, "delta": round(delta, 2)})
            time.sleep(0.25)
    report["drag"] = drags

    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("已写入", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
