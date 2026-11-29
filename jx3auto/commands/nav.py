"""nav 子命令：右键对准目标标签 → 走到 F 提示 → 交互。"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse, InterceptionUnavailable
from jx3auto.core.ps2 import Ps2Keyboard, Ps2Unavailable
from jx3auto.core.run import project_root
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav import task


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("nav", help="按目标标签导航（右键对准 → 走到 F 提示 → 交互）")
    parser.add_argument("--goto", action="store_true", help="对准并走向焦点目标，距离<3 按 F")
    parser.add_argument("--target", default="活动任务", help="焦点列表里的目标名")
    parser.add_argument("--qiqi", action="store_true", help="固定航线：活动任务板→柒柒（轻功）+ F")
    parser.add_argument("--no-select", action="store_true", help="跳过焦点列表选中（已手动选中时用）")
    parser.add_argument("--arrive", type=float, default=3.0, help="到达判定距离（米）")
    parser.add_argument("--align", action="store_true", help="右键小步转，直到目标标签水平居中")
    parser.add_argument("--walk", action="store_true", help="对准后按 W 小步走，看到 F 提示就停")
    parser.add_argument("--press-f", action="store_true", help="看到提示后按 F")
    parser.add_argument("--step-ms", type=int, default=300, help="每步走多少毫秒")
    parser.add_argument("--max-steps", type=int, default=12, help="最多走多少步")
    parser.add_argument("--label", default="label_huodong", help="目标标签模板名")
    parser.add_argument("--prompt", default="prompt_huodong", help="F 提示模板名")
    parser.add_argument("--shot", default="", help="结束后截图名（debug/nav/*.png）")
    parser.set_defaults(func=run)
    parser._root = root


def run(args: argparse.Namespace) -> int:
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("没找到游戏窗口")
        return 2
    ensure_foreground(info.hwnd)
    time.sleep(0.2)
    label_tpl, mask, prompt_tpl = task.load_templates(args.label, args.prompt)
    if label_tpl is None or mask is None or prompt_tpl is None:
        print("模板缺失：templates/nav/*.png")
        return 3

    ok = True
    try:
        kb = Ps2Keyboard()
        kb.open()
    except Ps2Unavailable as error:
        print(f"PS/2 键盘不可用：{error}")
        return 5
    try:
        if args.qiqi:
            from jx3auto.features.nav import routes

            routes.fly_board_to_qiqi(kb)
            time.sleep(1.5)
            task.interact(kb)
            time.sleep(1.0)
            if args.shot:
                out = project_root() / "debug" / "nav"
                out.mkdir(parents=True, exist_ok=True)
                save_image(out / f"{args.shot}.png", grab_window(info))
                print(f"截图 debug/nav/{args.shot}.png")
            print("ok qiqi route")
            return 0
        if args.goto:
            try:
                mouse = InterceptionMouse()
                mouse.open()
            except InterceptionUnavailable as error:
                print(f"Interception 不可用：{error}")
                return 4
            try:
                if not args.no_select:
                    task.select_focus_target(info, mouse, args.target, log=print)
                ok = task.goto_target(
                    info, mouse, kb, arrived_m=args.arrive, log=print
                )
            finally:
                mouse.close()
            if args.shot:
                out = project_root() / "debug" / "nav"
                out.mkdir(parents=True, exist_ok=True)
                save_image(out / f"{args.shot}.png", grab_window(info))
                print(f"截图 debug/nav/{args.shot}.png")
            print(f"ok goto={ok}")
            return 0 if ok else 1
        if args.align:
            try:
                mouse = InterceptionMouse()
                mouse.open()
            except InterceptionUnavailable as error:
                print(f"Interception 不可用：{error}")
                return 4
            try:
                ok = task.align_to_label(info, mouse, label_tpl, mask, kb=kb)
            finally:
                mouse.close()
        if ok and args.walk:
            found = task.walk_until_prompt(
                info,
                kb,
                prompt_tpl,
                label_tpl=label_tpl,
                label_mask=mask,
                step_ms=args.step_ms,
                max_steps=args.max_steps,
            )
            if found and args.press_f:
                time.sleep(0.3)
                task.interact(kb)
    finally:
        kb.close()
    if args.shot:
        out = project_root() / "debug" / "nav"
        out.mkdir(parents=True, exist_ok=True)
        time.sleep(0.4)
        save_image(out / f"{args.shot}.png", grab_window(info))
        print(f"截图 debug/nav/{args.shot}.png")
    print(f"ok align={args.align} walk={args.walk} f={args.press_f}")
    return 0 if ok else 1
