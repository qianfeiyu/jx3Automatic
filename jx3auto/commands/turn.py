"""`turn` 子命令：按住右键拖动鼠标转向（剑三的转向方式）。

默认走 Interception 驱动注入（需要管理员 + 驱动已安装并重启过）；
SendInput 在剑三里会被过滤，只留作调试用。
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import win32gui

from jx3auto.core.config import load_config
from jx3auto.core.input import right_drag
from jx3auto.core.interception_mouse import InterceptionMouse, InterceptionUnavailable
from jx3auto.core.ps2 import Ps2Mouse, Ps2Unavailable
from jx3auto.core.session import find_game_window
from jx3auto.core.window import ensure_foreground


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("turn", help="按住右键拖动转向（默认 Interception，需管理员）")
    parser.add_argument("--config", default=str(Path(root) / "config.yaml"), help="config.yaml 路径")
    parser.add_argument("--dx", type=int, default=300, help="水平拖动像素（正=右转，负=左转）")
    parser.add_argument("--deg", type=float, default=None, help="按角度转（正=右），用 --px-per-deg 换算")
    parser.add_argument("--px-per-deg", type=float, default=10.0, help="每度对应拖动像素（默认 10，按游戏灵敏度校准）")
    parser.add_argument("--dy", type=int, default=0, help="垂直拖动像素（可选，调俯仰）")
    parser.add_argument("--steps", type=int, default=20, help="分几步拖动（默认 20）")
    parser.add_argument("--ms", type=int, default=15, help="每步间隔毫秒")
    parser.add_argument("--sendinput", action="store_true", help="用 SendInput（剑三里无效，仅调试）")
    parser.add_argument("--ps2", action="store_true", help="用 PS/2 鼠标硬件注入（本机无 PS/2 鼠标，通常无效）")
    parser.add_argument("--no-focus", action="store_true", help="不强制切到游戏前台")
    parser.set_defaults(func=handle)


def handle(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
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
        # 发送前再确认一次前台（任务的控制台窗口可能在这期间抢焦点）
        for _ in range(5):
            ensure_foreground(info.hwnd)
            if win32gui.GetForegroundWindow() == info.hwnd:
                break
            time.sleep(0.1)

    dx = int(round(args.deg * args.px_per_deg)) if args.deg is not None else int(args.dx)

    try:
        if args.sendinput:
            right_drag(dx=dx, dy=args.dy, steps=args.steps, step_ms=args.ms)
        elif args.ps2:
            with Ps2Mouse() as mouse:
                mouse.right_drag(dx=dx, dy=args.dy, steps=args.steps, step_ms=args.ms)
        else:
            with InterceptionMouse() as mouse:
                mouse.right_drag(dx=dx, dy=args.dy, steps=args.steps, step_ms=args.ms)
    except (Ps2Unavailable, InterceptionUnavailable) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1
    except Exception as error:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}, ensure_ascii=False))
        return 1

    print(json.dumps({"ok": True, "dx": dx, "deg": args.deg, "focused": focused}, ensure_ascii=False))
    return 0
