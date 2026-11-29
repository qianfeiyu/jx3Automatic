"""qinggong 子命令：大轻功起飞/进段/切二级。"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from jx3auto.core.ps2 import Ps2Keyboard, Ps2Unavailable
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.qinggong import task


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("qinggong", help="大轻功：起飞、进段、切二级")
    parser.add_argument("--takeoff", action="store_true", help="双击W→空格→空格 起飞（逍遥游一段）")
    parser.add_argument("--space", type=int, default=0, help="继续按 N 次空格进下一段")
    parser.add_argument("--shift", action="store_true", help="按 Shift 切二级（鹤意）")
    parser.add_argument("--glide-ms", type=int, default=0, help="按住 W 平飞 N 毫秒")
    parser.add_argument("--run-ms", type=int, default=300, help="双击W到第一次空格的间隔")
    parser.add_argument("--jump-gap-ms", type=int, default=90, help="两次空格的间隔")
    parser.add_argument("--hold-run-ms", type=int, default=1000, help="第二次空格后按住 W 的时长")
    parser.add_argument("--no-focus", action="store_true", help="不抢焦点")
    parser.set_defaults(func=run)
    parser._root = root


def run(args: argparse.Namespace) -> int:
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("没找到游戏窗口")
        return 2
    if not args.no_focus:
        ensure_foreground(info.hwnd)
        time.sleep(0.15)
    try:
        kb = Ps2Keyboard()
        kb.open()
    except Ps2Unavailable as error:
        print(f"PS/2 键盘不可用：{error}")
        return 3
    try:
        if args.takeoff:
            task.takeoff(
                kb,
                run_ms=args.run_ms,
                jump_gap_ms=args.jump_gap_ms,
                hold_run_ms=args.hold_run_ms,
            )
        if args.space:
            task.advance(kb, args.space)
        if args.shift:
            task.shift_level(kb)
        if args.glide_ms:
            task.glide(kb, args.glide_ms)
    finally:
        kb.close()
    print(f"ok takeoff={args.takeoff} space={args.space} shift={args.shift} glide_ms={args.glide_ms}")
    return 0
