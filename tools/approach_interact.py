"""走到可交互距离内并交互（接任务/交任务用）。

实测换算（2026-11-19 在纯阳任务板前量的）：
  步行速度 ≈ 5 尺/秒
  交互范围 ≈ 3 尺内
所以「还差 N 尺」约等于「再走 (N-2)/5 秒」。

用法：
    python tools/approach_interact.py --distance 8.1        # 走约 1.2 秒再按 F
    python tools/approach_interact.py --walk 0.5 --key f     # 只按固定时长走
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402

FEET_PER_SECOND = 5.0   # 步行速度（尺/秒）
INTERACT_RANGE = 2.5    # 走到这个距离以内再按交互键


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--distance", type=float, default=None, help="当前还差多少尺")
    parser.add_argument("--walk", type=float, default=None, help="直接指定走多少秒")
    parser.add_argument("--key", default="f", help="交互键")
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()

    if args.walk is not None:
        seconds = args.walk
    elif args.distance is not None:
        seconds = max(0.0, (args.distance - INTERACT_RANGE) / FEET_PER_SECOND)
    else:
        print("需要 --distance 或 --walk")
        return 1

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)

    print(f"计划：前进 {seconds:.2f} 秒（约 {seconds * FEET_PER_SECOND:.1f} 尺）→ 按 {args.key}")
    if args.dry:
        return 0

    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    if seconds > 0:
        keys.key_down("w")
        time.sleep(seconds)
        keys.key_up("w")
        time.sleep(0.25)
    keys.press(args.key, hold_ms=60)
    print("已执行")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
