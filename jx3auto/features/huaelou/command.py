"""`huaelou-signin` 子命令：打开花萼楼领取每日签到。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from jx3auto.core.config import load_config
from jx3auto.features.huaelou.task import run


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("huaelou-signin", help="打开花萼楼领取每日签到（需管理员）")
    parser.add_argument("--config", default=str(Path(root) / "config.yaml"), help="config.yaml 路径")
    parser.add_argument("--dry-run", action="store_true", help="只截图判断，不点击")
    parser.set_defaults(func=handle)


def handle(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    result = run(config, dry_run=True if args.dry_run else None)
    result.write()
    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return 0 if result.ok else 1
