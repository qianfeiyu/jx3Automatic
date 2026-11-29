"""`key` 子命令：通过 PS/2 端口注入按键（需管理员 + 游戏前台）。"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import win32gui

from jx3auto.core.config import load_config
from jx3auto.core.ps2 import Ps2Keyboard, Ps2Unavailable, ps2_available
from jx3auto.core.session import find_game_window
from jx3auto.core.window import ensure_foreground


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("kbd", help="PS/2 硬件键盘注入（需管理员，游戏需前台）")
    parser.add_argument("--config", default=str(Path(root) / "config.yaml"), help="config.yaml 路径")
    parser.add_argument("--press", help="点按一个键：m / space / f10 / esc ...")
    parser.add_argument("--hold", help="按住一个键（配合 --ms）")
    parser.add_argument("--double", help="双击一个键（大轻功双击 W）")
    parser.add_argument("--text", help="输入一段 ASCII 文本")
    parser.add_argument("--ms", type=int, default=250, help="按住时长 / 双击间隔（毫秒）")
    parser.add_argument("--mod", action="append", default=[], help="修饰键 shift/ctrl/alt，可多次")
    parser.add_argument("--check", action="store_true", help="只检查驱动是否可用")
    parser.add_argument("--no-focus", action="store_true", help="不强制切到游戏前台")
    parser.set_defaults(func=handle)


def handle(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    if args.check:
        ok = ps2_available()
        print(json.dumps({"ok": ok, "ps2": "available" if ok else "unavailable"}, ensure_ascii=False))
        return 0 if ok else 1

    if not (args.press or args.hold or args.double or args.text):
        print("nothing to do: use --press/--hold/--double/--text/--check")
        return 2

    try:
        kb_cfg = config.get("keyboard") or {}
        kb = Ps2Keyboard(dll_path=kb_cfg.get("dll"), use_d2=bool(kb_cfg.get("use_d2", True)))
        kb.open()
    except Ps2Unavailable as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1

    focused = None
    if not args.no_focus:
        info = find_game_window(config.get("window", {}))
        for _ in range(15):
            ensure_foreground(info.hwnd)
            time.sleep(0.15)
            if win32gui.GetForegroundWindow() == info.hwnd:
                focused = True
                break
        if not focused:
            print(json.dumps({"ok": False, "error": "游戏窗口切不到前台"}, ensure_ascii=False))
            return 1
        time.sleep(0.3)

    try:
        if args.press:
            kb.press(args.press, hold_ms=args.ms, modifiers=args.mod)
        if args.hold:
            kb.hold(args.hold, args.ms)
        if args.double:
            kb.double_tap(args.double, gap_ms=args.ms)
        if args.text:
            kb.text(args.text)
    except Exception as error:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1

    print(json.dumps({"ok": True, "focused": focused}, ensure_ascii=False))
    return 0
