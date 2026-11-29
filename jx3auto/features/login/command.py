"""`login` 子命令：启动游戏并登录到世界。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from jx3auto.core.config import load_config
from jx3auto.features.login.task import run


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("login", help="启动游戏并登录到世界（需管理员）")
    parser.add_argument("--config", default=str(Path(root) / "config.yaml"), help="config.yaml 路径")
    parser.add_argument("--dry-run", action="store_true", help="只观察/不点击关键按钮")
    parser.add_argument(
        "--stop-after",
        choices=["launcher", "loading", "form", "select", "enter"],
        default=None,
        help="跑到指定阶段就收工（开发调试用）",
    )
    parser.add_argument("--resume", action="store_true", help="只等进世界，不再点任何按钮")
    parser.set_defaults(func=handle)


def handle(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    result = run(
        config,
        dry_run=True if args.dry_run else None,
        stop_after=args.stop_after,
        resume=args.resume,
    )
    result.write()
    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return 0 if result.ok else 1
