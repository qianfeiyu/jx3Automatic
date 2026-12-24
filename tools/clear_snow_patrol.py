"""在几个积雪刷新点之间巡航扫雪。

为什么不是原地傻等：单点雪堆刷完就不再出（实测一个点最多清 2 个，第三个必须换点），
原地等 3 分钟也等不到；而 1~4 号点彼此只隔 20~40 尺，走过去比干等快得多。

用法：
    python tools/clear_snow_patrol.py --need 3
    python tools/clear_snow_patrol.py --points 积雪-刷新点1,积雪-刷新点3 --need 3

约定：
- 每个点先走过去（goto_point --no-interact），再原地守 `--dwell` 秒；
- 看到「积雪」就按 F，等 3.5 秒让进度刷新；
- **进度以任务追踪栏的「清扫积雪 X/3」为准**，不是数按了几次 F
  （实测按 3 次只进 1 个：雪堆没刷新时按 F 是空按）。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DEFAULT_POINTS = ["积雪-刷新点1", "积雪-刷新点3", "积雪-刷新点5"]
TRACKER_REGION = (2050, 780, 520, 210)
PILE_REGION = (600, 280, 1500, 560)


def _ocr():
    from rapidocr_onnxruntime import RapidOCR

    if not hasattr(_ocr, "_engine"):
        _ocr._engine = RapidOCR()
    return _ocr._engine


def texts(frame, region):
    x, y, w, h = region
    crop = frame[y : y + h, x : x + w]
    result, _ = _ocr()(crop)
    return [str(row[1]) for row in (result or []) if len(row) >= 2]


def progress(frame) -> tuple[int, int, bool]:
    """返回 (已清, 总数, 是否已可交)。"""
    for text in texts(frame, TRACKER_REGION):
        if "可交" in text or "复命" in text:
            return (3, 3, True)
        hit = re.search(r"清扫积雪\D*(\d+)\s*/\s*(\d+)", text)
        if hit:
            return (int(hit.group(1)), int(hit.group(2)), False)
    return (0, 0, False)


def has_pile(frame) -> bool:
    return any("积雪" in t for t in texts(frame, PILE_REGION))


def walk_to(point: str) -> bool:
    cmd = [
        sys.executable,
        str(ROOT / "tools" / "goto_point.py"),
        "--target",
        point,
        "--rounds",
        "14",
        "--stop-units",
        "220",
        "--no-interact",
    ]
    print(f"  → 走向「{point}」")
    result = subprocess.run(cmd, cwd=str(ROOT))
    return result.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--points", default=",".join(DEFAULT_POINTS),
                        help="逗号分隔的刷新点名（data/quest_targets.json）")
    parser.add_argument("--need", type=int, default=3)
    parser.add_argument("--dwell", type=float, default=8.0, help="每个点守候秒数")
    parser.add_argument("--timeout", type=float, default=420.0)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.keyclient import KeyClient

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2

    def grab():
        return grab_window(info)

    points = [p.strip() for p in args.points.split(",") if p.strip()]
    started = time.time()
    cleared = 0

    # 先把真实进度读出来（可能已经扫了一部分）
    got, total, done = progress(grab())
    if got:
        cleared = got
        print(f"  当前进度 {got}/{total}")

    # 2026-12-24：以前只走一遍就退出，走到 2/3 时点 1/3/5 都没雪堆了只能停下
    # （实测 123 秒 2/3、退出码 3），还要人工补扫。现在按超时反复巡航：
    # 雪堆会刷新，整圈转完还没到 need 就再走一圈，直到做满或超时。
    rounds = 0
    while cleared < args.need and not done and time.time() - started <= args.timeout:
        rounds += 1
        if rounds > 1:
            print(f"  第 {rounds} 圈巡航（还差 {args.need - cleared} 堆）")
        for point in points:
            if cleared >= args.need or done:
                break
            if time.time() - started > args.timeout:
                print("  巡航超时")
                break
            walk_to(point)
            deadline = time.time() + args.dwell
            while time.time() < deadline and cleared < args.need:
                if has_pile(grab()):
                    keys.press("f", hold_ms=80)
                    time.sleep(3.5)
                    got, total, done = progress(grab())
                    if got > cleared:
                        print(f"    扫掉一个 → {got}/{total}")
                        cleared = got
                    if done:
                        break
                    deadline = max(deadline, time.time() + 2.0)
                else:
                    time.sleep(1.2)
            if done:
                break

    got, total, done = progress(grab())
    print(f"完成：进度 {got}/{total}{'（可交）' if done else ''}，巡航 {time.time() - started:.0f} 秒")
    return 0 if (got >= args.need or done) else 3


if __name__ == "__main__":
    raise SystemExit(main())
