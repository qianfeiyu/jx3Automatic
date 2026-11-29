"""命令行入口：组装调试命令与各功能模块的子命令。

结构约定：
- 通用能力在 ``jx3auto.core``；
- 业务功能在 ``jx3auto.features.<名字>/``，每个模块自己注册子命令与状态机；
- 本文件只做 argparse 组装，不放业务逻辑。
"""

from __future__ import annotations

import argparse
import sys

from jx3auto.commands import debug, key, nav, qinggong, turn
from jx3auto.core.run import project_root
from jx3auto.features.chabing import command as chabing_command
from jx3auto.features.huaelou import command as huaelou_command
from jx3auto.features.flight import command as flight_command
from jx3auto.features.login import command as login_command
from jx3auto.features.shenxing import command as shenxing_command


def build_parser() -> argparse.ArgumentParser:
    root = project_root()
    parser = argparse.ArgumentParser(
        prog="jx3auto",
        description="剑网3 视觉自动化：花萼楼签到 / 茶饼（规划中）",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    debug.register(subparsers, root)
    huaelou_command.register(subparsers, root)
    chabing_command.register(subparsers, root)
    login_command.register(subparsers, root)
    shenxing_command.register(subparsers, root)
    key.register(subparsers, root)
    turn.register(subparsers, root)
    qinggong.register(subparsers, root)
    nav.register(subparsers, root)
    flight_command.register(subparsers, root)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as error:  # noqa: BLE001 - CLI boundary
        print(f"error: {error}", file=sys.stderr)
        return 1
