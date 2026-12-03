#!/usr/bin/env python
"""按模板图在屏幕上找那个小图标，点它。

为什么需要它：任务追踪栏里的道具图标（比如「喂食小龟」的那个食盒）**位置会变**——
任务多了会往下挤、换了追踪顺序也会动，写死坐标迟早点空。
用模板匹配就能一直找到它。

用法：
    python tools/click_template.py --template quest/feed_item --dry-run
    python tools/click_template.py --template quest/feed_item
    python tools/click_template.py --template quest/feed_item --region 2100,700,460,400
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
    parser = argparse.ArgumentParser(description="模板匹配找图标并点击（走提权按键服务）")
    parser.add_argument("--template", required=True, help="模板名（不带到 .png），在 templates/ 下找")
    parser.add_argument("--threshold", type=float, default=0.85)
    parser.add_argument("--region", default="", help="只在这个区域找：x,y,w,h（客户区坐标）")
    parser.add_argument("--dry-run", action="store_true", help="只报告找到的位置，不点击")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    import win32gui

    from jx3auto.core.capture import grab_window
    from jx3auto.core.run import resolve_template
    from jx3auto.core.vision import best_match, load_template
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.keyclient import KeyClient

    path = resolve_template(ROOT / "templates", args.template)
    if path is None or not Path(path).exists():
        print(f"找不到模板：templates/{args.template}.png")
        return 2
    template = load_template(path)

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    frame = grab_window(info)

    offset = (0, 0)
    if args.region:
        parts = [int(v) for v in args.region.split(",")]
        if len(parts) != 4:
            print("--region 要写成 x,y,w,h")
            return 2
        x, y, w, h = parts
        frame = frame[y : y + h, x : x + w]
        offset = (x, y)

    match = best_match(frame, template, args.threshold)
    if match is None:
        print(f"屏幕上没找到「{args.template}」")
        return 3

    cx = int(match.center[0]) + offset[0]
    cy = int(match.center[1]) + offset[1]
    print(f"找到「{args.template}」score={match.score:.2f} 客户区({cx}, {cy})")
    if args.dry_run:
        print("（--dry-run：不点击）")
        return 0

    sx, sy = win32gui.ClientToScreen(info.hwnd, (cx, cy))
    client = KeyClient()
    if not client.ping():
        print("按键服务无响应：python tools/keyserver_ctl.py start")
        return 4
    client.click(sx, sy)
    print(f"已点击 客户区({cx}, {cy}) → 屏幕({sx}, {sy})")
    time.sleep(0.6)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
