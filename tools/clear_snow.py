#!/usr/bin/env python
"""守在一个雪堆刷新点，刷出来就扫（门派日常「清扫积雪」）。

为什么这么设计：雪堆是「7~8 个固定点随机刷出」，赶路去下一个点往往来不及，
而**原地等**反而稳——实测站在刷新点等一会儿就会刷出来。

逻辑：每 1.2 秒看一次屏幕中央有没有「积雪」，有就按 F，然后等 3 秒进度条
走完，计数 +1，直到够 3 个或超时。

用法：
    python tools/clear_snow.py --need 3 --timeout 180
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    parser = argparse.ArgumentParser(description="守在刷新点扫积雪")
    parser.add_argument("--need", type=int, default=3, help="需要扫几个")
    parser.add_argument("--timeout", type=float, default=240.0, help="最多守多少秒")
    parser.add_argument("--gap", type=float, default=1.2, help="多久看一眼")
    parser.add_argument("--label", default="积雪", help="刷新目标的名字（屏幕上会显示）")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from rapidocr_onnxruntime import RapidOCR

    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.coords import read_coords
    from jx3auto.features.flight.keyclient import KeyClient

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应：python tools/keyserver_ctl.py start")
        return 4
    keys.release_all()
    ocr = RapidOCR()

    # 只看屏幕中间那一带：目标名字/交互提示都出现在角色附近
    region = (600, 280, 1500, 560)

    def look(frame) -> bool:
        x, y, w, h = region
        result, _ = ocr(frame[y : y + h, x : x + w])
        for row in result or []:
            if len(row) >= 2 and args.label in str(row[1]):
                return True
        return False

    cleared = 0
    deadline = time.time() + args.timeout
    print(f"守着扫「{args.label}」，目标 {args.need} 个，最多守 {args.timeout:.0f} 秒…")
    while cleared < args.need and time.time() < deadline:
        frame = grab_window(info)
        if not look(frame):
            time.sleep(args.gap)
            continue
        print(f"  看到「{args.label}」→ 按 F")
        keys.press("f", hold_ms=80)
        # 等进度条走完（实测约 3 秒）；期间别按别的键
        time.sleep(3.6)
        cleared += 1
        before = read_coords(grab_window(info))
        where = f" ({before.x:.0f}, {before.y:.0f})" if before else ""
        print(f"  第 {cleared} 个扫完{where}")

    if cleared >= args.need:
        print(f"完成：扫了 {cleared} 个")
        return 0
    print(f"超时：只扫了 {cleared} 个（可能刷新点没刷出，或位置不在刷新点上）")
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
