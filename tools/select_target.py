"""在「目标/焦点列表」里点选一行，让小地图/画面出现该目标的指引。

位置（2026-11-19 实测，2560×1351）：
  标题「目标/焦点列表」 y≈915
  第一行             y≈958
  底部 NPC 标签       y≈1229
行高约 34 像素，行内点击 x≈2075。
"""
from __future__ import annotations
import argparse, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jx3auto.features.flight.keyclient import KeyClient

ROW_X = 2075
FIRST_ROW_Y = 958
ROW_HEIGHT = 34


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--row", type=int, default=0, help="第几行（0=第一个）")
    parser.add_argument("--x", type=int, default=ROW_X)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    y = FIRST_ROW_Y + args.row * ROW_HEIGHT
    print(f"点选第 {args.row + 1} 行：({args.x}, {y})")
    keys.click(args.x, y)
    time.sleep(0.8)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
