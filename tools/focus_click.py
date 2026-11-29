"""按名字点选「目标/焦点列表」里的目标。

列表按距离排序（离得越近越靠前），顺序不固定，所以**必须读名字再点**，
不能按固定行号点。

用法：
    python tools/focus_click.py --list                # 只列出当前列表
    python tools/focus_click.py --match 活动任务       # 点选名字匹配的那一行
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402

# 列表区域（2026-11-19 实测，2560×1351）
REGION = (2000, 930, 2320, 1240)
CLICK_X = 2075
ROW_HALF = 10


def read_rows(frame) -> list[tuple[int, str]]:
    """返回 [(行中心 y, 名字)]，已去重并按 y 排序。"""
    import cv2
    from rapidocr_onnxruntime import RapidOCR

    x0, y0, x1, y1 = REGION
    reg = frame[y0:y1, x0:x1]
    if reg.size == 0:
        return []
    big = cv2.resize(reg, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    result, _ = RapidOCR()(big)
    rows: dict[int, str] = {}
    for item in result or []:
        text = str(item[1]).strip()
        # 跳过百分比、纯数字、符号
        if not text or "%" in text or text.replace(".", "").isdigit():
            continue
        if len(text) < 2:
            continue
        ys = [p[1] / 2.0 + y0 for p in item[0]]
        xs = [p[0] / 2.0 + x0 for p in item[0]]
        if min(xs) > 2150:  # 右侧是百分比列
            continue
        key = int(round(min(ys) / 5.0)) * 5
        rows.setdefault(key, text)
    return sorted((y + 10, name) for y, name in rows.items())


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--match", default=None, help="要点选的名字（可部分匹配）")
    parser.add_argument("--list", action="store_true", help="只列出来")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    frame = grab_window(info)
    rows = read_rows(frame)
    print(f"列表里 {len(rows)} 行：")
    for y, name in rows:
        print(f"   y={y:>4} {name}")

    if args.list or not args.match:
        return 0

    target = next((row for row in rows if args.match in row[1]), None)
    if target is None:
        print(f"没找到含「{args.match}」的行")
        return 1
    y, name = target
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    print(f"点选「{name}」→ ({CLICK_X}, {y})")
    keys.click(CLICK_X, y)
    time.sleep(0.8)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
