"""宿主级调试命令：环境、窗口、截图、模板定位与校准点击。

这些命令不绑定任何业务功能，用来在真机上排查「窗口/截图/模板/坐标」问题。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from jx3auto.core.capture import draw_grid, grab_window, load_image, save_image
from jx3auto.core.config import load_config
from jx3auto.core.input import hotkey
from jx3auto.core.run import project_root, resolve_template, wait_for_template
from jx3auto.core.session import GameSession
from jx3auto.core.vision import annotate, best_match, match_template
from jx3auto.core.window import (
    WindowInfo,
    ensure_foreground,
    find_window,
    info_for_hwnd,
    list_windows,
    physical_client_rect,
    set_topmost,
)


def _window_from_args(config: dict, args: argparse.Namespace) -> WindowInfo:
    window_cfg = config.get("window", {})
    title = getattr(args, "title", None)
    hwnd = getattr(args, "hwnd", None)
    return find_window(
        title_contains=[title] if title else window_cfg.get("title_contains"),
        process_names=None if title else window_cfg.get("process_names"),
        hwnd=hwnd,
        min_client=tuple(window_cfg.get("min_client_size", [800, 600])),
    )


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _parse_box(text: str) -> tuple[int, int, int, int]:
    parts = [part.strip() for part in text.replace("，", ",").split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("box must be x,y,w,h")
    try:
        x, y, w, h = (int(float(part)) for part in parts)
    except ValueError as error:
        raise argparse.ArgumentTypeError("box must be four numbers: x,y,w,h") from error
    if w <= 0 or h <= 0:
        raise argparse.ArgumentTypeError("box width/height must be positive")
    return x, y, w, h


def cmd_doctor(args: argparse.Namespace) -> int:
    import cv2 as _cv2

    from jx3auto.core.dpi import AWARENESS
    from jx3auto.core.input import virtual_screen

    print(f"python: {sys.version.split()[0]} ({sys.executable})")
    print(f"opencv: {_cv2.__version__}")
    print(f"dpi-awareness: {AWARENESS}")
    print(f"virtual-screen: {virtual_screen()}")
    print(f"project-root: {project_root()}")
    print(f"config: {Path(args.config).resolve()} exists={Path(args.config).is_file()}")
    print("visible windows:")
    for info in list_windows(min_client=(1, 1))[:15]:
        print(f"  {info.describe()}")
    try:
        config = load_config(args.config)
        info = _window_from_args(config, args)
        print(f"matched window: {info.describe()}")
    except Exception as error:  # noqa: BLE001 - diagnostic command
        print(f"no game window matched: {error}")
    return 0


def cmd_windows(args: argparse.Namespace) -> int:
    windows = list_windows(min_client=(1, 1))
    print(f"{len(windows)} visible windows")
    for info in windows:
        print(f"  {info.describe()}")
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    info = _window_from_args(config, args)
    if args.focus:
        set_topmost(info.hwnd, True)
        try:
            ensure_foreground(info.hwnd)
            fresh = info_for_hwnd(info.hwnd)
            if fresh is not None:
                info = fresh
            frame = grab_window(info)
        finally:
            set_topmost(info.hwnd, False)
    else:
        frame = grab_window(info)
    out = Path(args.out) if args.out else project_root() / "debug" / "captures" / f"{_stamp()}.png"
    save_image(out, frame)
    phys_left, phys_top, phys_width, phys_height = physical_client_rect(info)
    result = {
        "path": str(out.resolve()),
        "window": info.describe(),
        "width": phys_width,
        "height": phys_height,
    }
    if args.grid:
        grid_path = out.with_name(out.stem + "_grid.png")
        save_image(grid_path, draw_grid(frame, step=args.grid_step))
        result["grid_path"] = str(grid_path.resolve())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_crop(args: argparse.Namespace) -> int:
    source = Path(args.src)
    image = load_image(source)
    x, y, w, h = _parse_box(args.box)
    height, width = image.shape[:2]
    if x < 0 or y < 0 or x + w > width or y + h > height:
        print(f"box {x},{y},{w},{h} is outside image {width}x{height}", file=sys.stderr)
        return 2
    crop = image[y : y + h, x : x + w].copy()
    if args.name:
        out = project_root() / "templates" / f"{args.name}.png"
    elif args.out:
        out = Path(args.out)
    else:
        out = project_root() / "templates" / f"crop_{_stamp()}.png"
    if out.suffix == "":
        out = out.with_suffix(".png")
    save_image(out, crop)
    print(
        json.dumps(
            {"path": str(out.resolve()), "box": [x, y, w, h], "size": [w, h]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_find(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    info = _window_from_args(config, args)
    if args.focus:
        ensure_foreground(info.hwnd)
        fresh = info_for_hwnd(info.hwnd)
        if fresh is not None:
            info = fresh
    frame = grab_window(info)
    template_path = resolve_template(project_root(), args.template)
    template = load_image(template_path)
    matches = match_template(frame, template, threshold=args.threshold, max_results=args.top)
    best = matches[0] if matches else None
    print(
        json.dumps(
            {
                "window": info.describe(),
                "template": str(template_path),
                "count": len(matches),
                "best": best.as_dict() if best else None,
                "matches": [match.as_dict() for match in matches],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.annotate is not None:
        out = (
            Path(args.annotate)
            if args.annotate
            else project_root() / "debug" / "annotated" / f"{_stamp()}_find.png"
        )
        save_image(out, annotate(frame, matches, "match"))
        print(f"annotated: {out.resolve()}")
    return 0


def cmd_click(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    info = _window_from_args(config, args)
    if args.focus or not args.dry_run:
        ensure_foreground(info.hwnd)
        fresh = info_for_hwnd(info.hwnd)
        if fresh is not None:
            info = fresh
    frame = grab_window(info)
    template_path = resolve_template(project_root(), args.template)
    template = load_image(template_path)
    match = best_match(frame, template, threshold=args.threshold)
    if match is None:
        out = project_root() / "debug" / "annotated" / f"{_stamp()}_click_miss.png"
        save_image(out, annotate(frame, [], "miss"))
        print(
            json.dumps(
                {"ok": False, "error": "template not found", "annotated": str(out)},
                ensure_ascii=False,
            )
        )
        return 1
    annotated = annotate(frame, [match], "click")
    out = project_root() / "debug" / "annotated" / f"{_stamp()}_click.png"
    save_image(out, annotated)
    if args.dry_run:
        print(
            json.dumps(
                {"ok": True, "dry_run": True, "match": match.as_dict(), "annotated": str(out)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    if not ensure_foreground(info.hwnd):
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": "cannot bring the target window to the foreground; click aborted",
                },
                ensure_ascii=False,
            )
        )
        return 2
    fresh = info_for_hwnd(info.hwnd)
    if fresh is not None:
        info = fresh
    session = GameSession(info, config.get("input", {}))
    session.click_match(match)
    time.sleep(args.wait)
    after = session.grab()
    after_path = out.with_name(out.stem + "_after.png")
    save_image(after_path, after)
    result = {"ok": True, "match": match.as_dict(), "annotated": str(out), "after": str(after_path)}
    if args.verify:
        verify_path = resolve_template(project_root(), args.verify)
        verify_tpl = load_image(verify_path)
        found, verify_frame = wait_for_template(
            session, verify_tpl, args.verify_timeout, threshold=args.threshold, present=True
        )
        result["verified"] = found is not None
        if verify_frame is not None:
            verify_out = out.with_name(out.stem + "_verify.png")
            save_image(verify_out, annotate(verify_frame, [found] if found else [], "verify"))
            result["verify_image"] = str(verify_out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("verified", True) is not False else 1


def cmd_click_at(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    info = _window_from_args(config, args)
    set_topmost(info.hwnd, True)
    try:
        if not ensure_foreground(info.hwnd):
            print(json.dumps({"ok": False, "error": "cannot focus window"}, ensure_ascii=False))
            return 2
        fresh = info_for_hwnd(info.hwnd)
        if fresh is not None:
            info = fresh
        session = GameSession(info, config.get("input", {}))
        left, top = session.origin
        session.click_client(args.x, args.y)
        time.sleep(args.wait)
        after = session.grab()
    finally:
        set_topmost(info.hwnd, False)
    out = project_root() / "debug" / "annotated" / f"{_stamp()}_click_at.png"
    save_image(out, after)
    print(
        json.dumps(
            {
                "ok": True,
                "client": [args.x, args.y],
                "screen": [left + args.x, top + args.y],
                "after": str(out.resolve()),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_key(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    info = _window_from_args(config, args)
    set_topmost(info.hwnd, True)
    try:
        if not ensure_foreground(info.hwnd):
            print(json.dumps({"ok": False, "error": "cannot focus window"}, ensure_ascii=False))
            return 2
        hotkey(args.keys)
        time.sleep(args.wait)
        after = grab_window(info)
    finally:
        set_topmost(info.hwnd, False)
    out = project_root() / "debug" / "annotated" / f"{_stamp()}_key.png"
    save_image(out, after)
    print(
        json.dumps({"ok": True, "keys": args.keys, "after": str(out.resolve())}, ensure_ascii=False, indent=2)
    )
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    import cv2

    width, height = 800, 600
    image = np.full((height, width, 3), 32, dtype=np.uint8)
    cv2.rectangle(image, (500, 100), (700, 150), (70, 70, 90), -1)
    cv2.rectangle(image, (500, 100), (700, 150), (160, 160, 180), 2)
    cv2.putText(image, "SIGN IN", (545, 132), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (240, 240, 240), 2, cv2.LINE_AA)
    template = image[105:145, 505:695].copy()
    match = best_match(image, template, threshold=0.99)
    assert match is not None, "self-test failed: exact template not found"
    assert abs(match.center[0] - 600) <= 2 and abs(match.center[1] - 125) <= 2, match
    blank = np.full((height, width, 3), 32, dtype=np.uint8)
    assert best_match(blank, template, threshold=0.8) is None, "self-test failed: matched a blank image"
    multiple = match_template(image, template, threshold=0.99)
    assert len(multiple) == 1, f"self-test failed: expected 1 match, got {len(multiple)}"
    print(json.dumps({"ok": True, "match": match.as_dict()}, ensure_ascii=False, indent=2))
    return 0


def _add_common(parser: argparse.ArgumentParser, config_default: Path) -> None:
    parser.add_argument("--config", default=str(config_default), help="config.yaml 路径")
    parser.add_argument("--title", help="窗口标题子串（覆盖配置）")
    parser.add_argument("--hwnd", type=lambda value: int(value, 0), help="窗口句柄（十进制或 0x…）")


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    config_path = Path(root) / "config.yaml"

    p = subparsers.add_parser("doctor", help="环境与窗口诊断")
    _add_common(p, config_path)
    p.set_defaults(func=cmd_doctor)

    p = subparsers.add_parser("windows", help="列出可见窗口")
    _add_common(p, config_path)
    p.set_defaults(func=cmd_windows)

    p = subparsers.add_parser("capture", help="截取游戏客户区")
    _add_common(p, config_path)
    p.add_argument("--out", help="输出 png 路径")
    p.add_argument("--grid", action="store_true", help="额外保存 100px 坐标网格")
    p.add_argument("--grid-step", type=int, default=100)
    p.add_argument("--focus", action="store_true", help="先切到前台")
    p.set_defaults(func=cmd_capture)

    p = subparsers.add_parser("crop", help="从截图裁模板")
    p.add_argument("--src", required=True)
    p.add_argument("--box", required=True, help="x,y,w,h")
    p.add_argument("--name", help="模板名，如 huaelou/draw_box")
    p.add_argument("--out", help="显式输出路径")
    p.set_defaults(func=cmd_crop)

    p = subparsers.add_parser("find", help="截图并定位模板")
    _add_common(p, config_path)
    p.add_argument("--template", required=True)
    p.add_argument("--threshold", type=float, default=0.85)
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--annotate", nargs="?", const="", default=None, help="保存标注图")
    p.add_argument("--focus", action="store_true", help="先切到前台")
    p.set_defaults(func=cmd_find)

    p = subparsers.add_parser("click", help="截图、定位模板并点击")
    _add_common(p, config_path)
    p.add_argument("--template", required=True)
    p.add_argument("--threshold", type=float, default=0.85)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--wait", type=float, default=0.6)
    p.add_argument("--verify", help="点击后应出现的模板")
    p.add_argument("--verify-timeout", type=float, default=5.0)
    p.add_argument("--focus", action="store_true", help="先切到前台")
    p.set_defaults(func=cmd_click)

    p = subparsers.add_parser("click-at", help="点击客户区坐标（校准用）")
    _add_common(p, config_path)
    p.add_argument("--x", type=int, required=True)
    p.add_argument("--y", type=int, required=True)
    p.add_argument("--wait", type=float, default=0.8)
    p.set_defaults(func=cmd_click_at)

    p = subparsers.add_parser("key", help="发送按键/组合键并截图")
    _add_common(p, config_path)
    p.add_argument("--keys", required=True, help="如 esc、u、ctrl+u")
    p.add_argument("--wait", type=float, default=0.8)
    p.set_defaults(func=cmd_key)

    p = subparsers.add_parser("selftest", help="合成图像自测")
    p.set_defaults(func=cmd_selftest)
