#!/usr/bin/env python
"""把若干条录制路线串成一条日常链。

一条链就是一个 JSON 文件（``data/chains/<名字>.json``）：

    {
      "name": "抄碑文",
      "steps": [
        {"route": "route_chaobeiwen_1126-235405", "walk_target": "抄碑文-任务点", "wait_s": 11},
        {"route": "route_beiwen_back_1126-235641",  "walk_target": "纯阳日常-柒柒"}
      ]
    }

每步做三件事：
  1. 回放该路线（`route_replay.py`：起点校验 → 朝向对齐 → 带纠偏的回放）
  2. 落地后走到 ``walk_target``（goto_point，进范围内按 F）
  3. 等待 ``wait_s`` 秒（给进度条、读条、对话这类非按键交互留时间）

用法：
    python tools/route_chain.py --list
    python tools/route_chain.py --chain chaobeiwen --dry-run
    python tools/route_chain.py --chain chaobeiwen
    python tools/route_chain.py --chain chaobeiwen --from 2   # 从第 2 步接着跑
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAINS = ROOT / "data" / "chains"
ROUTES = ROOT / "data" / "flights"


def load_chain(name: str) -> dict:
    """读并校验一条链；结构不对就直接报错，别跑一半才发现。"""
    path = CHAINS / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(f"没有这条链：{path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    steps = data.get("steps") or []
    if not steps:
        raise ValueError(f"{path} 里没有任何步骤")
    for index, step in enumerate(steps, 1):
        route = str(step.get("route", "")).strip()
        clicks = step.get("click_text") or []
        if not route and not clicks:
            raise ValueError(f"第 {index} 步既没有 route 也没有 click_text")
        if route and not (ROUTES / route).is_dir():
            raise ValueError(f"第 {index} 步的路线不存在：data/flights/{route}")
    return data


def list_chains() -> list[str]:
    if not CHAINS.is_dir():
        return []
    return sorted(p.stem for p in CHAINS.glob("*.json"))


def describe(chain: dict) -> str:
    lines = [f"链：{chain.get('name', '未命名')}（{len(chain['steps'])} 步）"]
    for index, step in enumerate(chain["steps"], 1):
        route = step.get("route") or "（不飞行）"
        clicks = step.get("click_text") or []
        walk = step.get("walk_target") or "（不走动）"
        wait = float(step.get("wait_s", 0) or 0)
        via = str(step.get("via", "") or "")
        via_txt = f"（走不通先绕 {via}）" if via else ""
        tail = f" 等 {wait:.0f}s{via_txt}" if wait > 0 else via_txt
        names = [c.get("text", "") if isinstance(c, dict) else str(c) for c in clicks]
        click_txt = f" 点[{'/'.join(names)}]" if names else ""
        lines.append(f"  {index}. {route} → {walk}{click_txt}{tail}")
    return "\n".join(lines)


def clear_ui(log=print) -> None:
    """按两次 ESC 清掉残留弹窗。

    实测坑（2026-11-29）：上一步在目标点按 F 会弹出任务对话，窗口开着时
    游戏吞掉 WASD——按键服务日志显示 play 正常执行，角色却一动不动。
    """
    try:
        sys.path.insert(0, str(ROOT))
        from jx3auto.features.flight.keyclient import KeyClient

        keys = KeyClient()
        for _ in range(2):
            keys.press("esc", 60)
            time.sleep(0.35)
        log("  → 已按 ESC 清弹窗")
    except Exception as error:  # noqa: BLE001 - 清 UI 失败不该中断整条链
        log(f"  → 清弹窗失败（忽略）：{error}")


def click_texts(texts: list, dry_run: bool = False) -> int:
    """依次点屏幕上的文字（例如先点任务名展开详情，再点「接受任务」）。

    每一项可以是字符串，也可以是 {"text": ..., "region": "x,y,w,h"}——
    **限定区域很重要**：同一个任务名在右侧任务追踪栏里也会出现，
    不限定就会点到追踪栏上去（2026-12-04 实测）。
    """
    for item in texts:
        if isinstance(item, dict):
            text = str(item.get("text", ""))
            region = str(item.get("region", "") or "")
        else:
            text = str(item)
            region = ""
        cmd = [sys.executable, str(ROOT / "tools" / "click_text.py"), "--text", text]
        if region:
            cmd += ["--region", region]
        if dry_run:
            cmd.append("--dry-run")
        print(f"  → 点击「{text}」")
        result = subprocess.run(cmd, cwd=str(ROOT))
        if result.returncode != 0:
            print(f"  ✗ 点不到「{text}」（退出码 {result.returncode}）")
            return result.returncode
        time.sleep(0.8)
    return 0


def run_step(index: int, step: dict, dry_run: bool = False) -> int:
    """跑一步，返回退出码。"""
    route = str(step.get("route", "") or "")
    walk_target = str(step.get("walk_target", "") or "")
    walk_via = str(step.get("via", "") or "")
    wait_s = float(step.get("wait_s", 0) or 0)

    cmd = [sys.executable, str(ROOT / "tools" / "route_replay.py"),
           "--route", str(ROUTES / route)]
    if route and walk_target:
        cmd += ["--walk-target", walk_target]
    if walk_via:
        cmd += ["--walk-via", walk_via]
    land = str(step.get("land", "") or "")
    if land:
        cmd += ["--land", land]
    extra_tail = float(step.get("extra_tail", 0) or 0)
    if extra_tail > 0:
        cmd += ["--extra-tail", str(extra_tail)]
    if dry_run:
        cmd.append("--dry-run")

    if not dry_run and step.get("clear_ui", True):
        clear_ui()

    clicks = step.get("click_text") or []
    if clicks:
        code = click_texts(clicks, dry_run=dry_run)
        if code != 0:
            return code

    if route:
        print(f"  → 回放 {route}" + (f"，落地后走向「{walk_target}」" if walk_target else ""))
        result = subprocess.run(cmd, cwd=str(ROOT))
        if result.returncode != 0:
            print(f"  ✗ 回放失败（退出码 {result.returncode}），链在这里停下")
            return result.returncode

    if wait_s > 0:
        print(f"  → 等 {wait_s:.0f} 秒（进度条/对话）")
        if not dry_run:
            time.sleep(wait_s)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="按 data/chains/*.json 串行跑若干条路线")
    parser.add_argument("--list", action="store_true", help="列出所有链")
    parser.add_argument("--chain", default="", help="链的名字（data/chains/<名字>.json）")
    parser.add_argument("--from", dest="start_at", type=int, default=1, help="从第几步开始（默认 1）")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不真跑")
    args = parser.parse_args(argv)

    if args.list:
        names = list_chains()
        if not names:
            print(f"还没有任何链（放 JSON 到 {CHAINS}）")
            return 0
        for name in names:
            print(f"  {name}")
        return 0

    if not args.chain:
        parser.error("要么 --list，要么 --chain <名字>")

    try:
        chain = load_chain(args.chain)
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as error:
        print(f"链有问题：{error}")
        return 2

    print(describe(chain))
    if args.dry_run:
        print("（--dry-run：只打印计划）")
    print()

    steps = chain["steps"]
    start = max(1, min(args.start_at, len(steps)))
    for index in range(start, len(steps) + 1):
        print(f"[{index}/{len(steps)}]")
        code = run_step(index, steps[index - 1], dry_run=args.dry_run)
        if code != 0:
            return code
        print(f"  ✓ 第 {index} 步完成\n")

    print(f"链「{chain.get('name', args.chain)}」全部完成")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
