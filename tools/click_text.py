#!/usr/bin/env python
"""在屏幕上找到一段文字，点它。

为什么不用写死坐标：剑三的对话框位置会跟着分辨率、界面缩放、面板多少变化，
写死坐标改天就点空。OCR 找文字再算中心，稳得多。

用法：
    python tools/click_text.py --text 接受任务
    python tools/click_text.py --text 接受任务 --region 0,120,520,420
    python tools/click_text.py --text 接受任务 --dry-run

点击走提权按键服务（游戏是高完整性进程，普通进程的点击会被 UIPI 丢掉）。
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
    parser = argparse.ArgumentParser(description="OCR 找到文字并点击（走提权按键服务）")
    parser.add_argument("--text", required=True, help="要点的文字（包含即算命中）")
    parser.add_argument("--region", default="", help="只在这个区域找：x,y,w,h（客户区坐标）")
    parser.add_argument("--dry-run", action="store_true", help="只报告找到的位置，不点击")
    parser.add_argument("--wait", type=float, default=0.0, help="点击前等这么久（等面板动画）")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    import win32gui

    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.keyclient import KeyClient

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    if args.wait > 0:
        time.sleep(args.wait)

    frame = grab_window(info)
    region = None
    if args.region:
        parts = [int(v) for v in args.region.split(",")]
        if len(parts) != 4:
            print("--region 要写成 x,y,w,h")
            return 2
        x, y, w, h = parts
        region = (x, y, w, h)
        crop = frame[y : y + h, x : x + w]
        offset = (x, y)
    else:
        crop = frame
        offset = (0, 0)

    from rapidocr_onnxruntime import RapidOCR

    ocr = RapidOCR()
    result, _ = ocr(crop)

    hits = []
    for box, text, score in result or []:
        if args.text in str(text):
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            cx = int(sum(xs) / len(xs)) + offset[0]
            cy = int(sum(ys) / len(ys)) + offset[1]
            hits.append((cx, cy, str(text), float(score)))

    if not hits:
        print(f"没找到「{args.text}」")
        return 3

    hits.sort(key=lambda item: item[3], reverse=True)
    cx, cy, text, score = hits[0]
    print(f"找到「{text}」score={score:.2f} 位置 ({cx}, {cy})" + (f"，共 {len(hits)} 处" if len(hits) > 1 else ""))
    if args.dry_run:
        print("（--dry-run：不点击）")
        return 0

    # 关键：按键服务的 click 用的是**屏幕绝对坐标**，而我们 OCR 到的是客户区坐标。
    # 本机客户区原点在屏幕 (0, 29)，不换算就会点高一行（2026-12-04 实测点空）。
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
