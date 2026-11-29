"""小步走向目标并交互：每走一小段按一次 F，画面大幅变化就说明面板开了。

为什么不用固定时长：步行速度估不准（主人：0.5 秒那是轻功在天上飞的速度）。
"""
from __future__ import annotations
import argparse, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jx3auto.features.flight.keyclient import KeyClient
from jx3auto.features.flight.coords import read_coords


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--steps", type=int, default=6)
    parser.add_argument("--step-ms", type=int, default=500)
    parser.add_argument("--key", default="f")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    import numpy as np
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    def frame():
        return grab_window(info)

    def coord_xy():
        c = read_coords(frame())
        return None if c is None else (c.x, c.y)

    start = coord_xy()
    before = frame()
    for step in range(1, args.steps + 1):
        keys.key_down("w")
        time.sleep(args.step_ms / 1000.0)
        keys.key_up("w")
        time.sleep(0.3)
        mid = coord_xy()
        now = frame()
        moved = None
        if start and mid:
            moved = ((mid[0] - start[0]) ** 2 + (mid[1] - start[1]) ** 2) ** 0.5
        diff = float(np.abs(before.astype(int) - now.astype(int)).mean())
        print(f"  第 {step} 步：累计位移 {None if moved is None else round(moved)} · 画面变化 {diff:.1f}")
        keys.press(args.key, hold_ms=60)
        time.sleep(0.5)
        after = frame()
        change = float(np.abs(now.astype(int) - after.astype(int)).mean())
        print(f"     按 {args.key} 后画面变化 {change:.1f}")
        if change > 12:  # 面板弹出通常会让画面大幅变化
            print("     画面明显变化 → 可能已打开")
            return 0
    print("走完所有步数，未检测到明显变化")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
