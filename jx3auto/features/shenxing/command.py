"""`shenxing` 子命令：用神行千里传送到指定目的地。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from jx3auto.core.config import load_config
from jx3auto.features.shenxing.task import run


def register(subparsers: argparse._SubParsersAction, root: Path) -> None:
    parser = subparsers.add_parser("shenxing", help="神行千里传送到指定目的地（需管理员）")
    parser.add_argument("--config", default=str(Path(root) / "config.yaml"), help="config.yaml 路径")
    parser.add_argument("--to", default=None, help="目的地 key，如 纯阳（缺省用 config 的 shenxing.default）")
    parser.add_argument("--dry-run", action="store_true", help="只打开面板确认，不传送")
    parser.set_defaults(func=handle)


def handle(args: argparse.Namespace) -> int:
    config = load_config(Path(args.config))
    result = run(config, target=args.to, dry_run=True if args.dry_run else None)
    result.write()
    print(json.dumps(result.as_dict(), ensure_ascii=False, indent=2))
    return 0 if result.ok else 1
