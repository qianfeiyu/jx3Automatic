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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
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
        goto_target = str(step.get("goto", "")).strip()
        templates = step.get("click_template") or []
        snow = step.get("clear_snow")
        points = step.get("click_points") or []
        keys_list = step.get("press_keys") or []
        interact = str(step.get("interact", "") or "")
        if not (route or clicks or goto_target or templates or snow or points or keys_list or interact):
            raise ValueError(
                f"第 {index} 步没有任何动作（route / goto / click_text / click_template 都为空）"
            )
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
        route = step.get("route") or ("goto " + str(step.get("goto")) if step.get("goto") else "（不飞行）")
        clicks = step.get("click_text") or []
        walk = step.get("walk_target") or "（不走动）"
        wait = float(step.get("wait_s", 0) or 0)
        wait_complete = float(step.get("wait_complete", 0) or 0)
        via = str(step.get("via", "") or "")
        via_txt = f"（走不通先绕 {via}）" if via else ""
        tail = f" 等 {wait:.0f}s{via_txt}" if wait > 0 else via_txt
        if wait_complete > 0:
            tail += f" 等完成≤{wait_complete:.0f}s"
        names = [c.get("text", "") if isinstance(c, dict) else str(c) for c in clicks]
        click_txt = f" 点[{'/'.join(names)}]" if names else ""
        tpls = step.get("click_template") or []
        tpl_names = [t.get("template", "") if isinstance(t, dict) else str(t) for t in tpls]
        tpl_txt = f" 图标[{'/'.join(tpl_names)}]" if tpl_names else ""
        if step.get("clear_snow"):
            tpl_txt += " 巡航扫雪"
        if step.get("click_points"):
            tpl_txt += " 点坐标%s" % step["click_points"]
        if step.get("press_keys"):
            tpl_txt += " 按键%s" % step["press_keys"]
        if step.get("interact"):
            tpl_txt += " 对话「%s」" % step["interact"]
        lines.append(f"  {index}. {route} → {walk}{click_txt}{tpl_txt}{tail}")
    return "\n".join(lines)


def _find_text_best(frame, text: str, region: tuple[int, int, int, int] | None):
    """OCR 找文字，返回最高分命中的中心 (cx, cy)。复用进程内的 OCR 引擎。"""
    from jx3auto.core.ocr import engine

    crop = frame
    ox = oy = 0
    if region is not None:
        x, y, w, h = region
        crop = frame[y : y + h, x : x + w]
        ox, oy = x, y
    try:
        result, _ = engine()(crop)
    except Exception:  # noqa: BLE001
        return None
    hits = []
    for row in result or []:
        if len(row) < 3:
            continue
        box, got, score = row[0], str(row[1]), float(row[2])
        if text not in got:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        hits.append((score, int(sum(xs) / len(xs)) + ox, int(sum(ys) / len(ys)) + oy))
    if not hits:
        return None
    hits.sort(reverse=True)
    return hits[0][1], hits[0][2]


def click_texts(texts: list, dry_run: bool = False) -> int:
    """依次点屏幕上的文字（例如先点任务名展开详情，再点「接受任务」）。

    每一项可以是字符串，也可以是 {"text": ..., "region": "x,y,w,h"}——
    **限定区域很重要**：同一个任务名在右侧任务追踪栏里也会出现，
    不限定就会点到追踪栏上去（2026-12-04 实测）。
    """
    # 2026-12-16 优化：以前每个点击都起一个 click_text.py 子进程，每次都要重新
    # import + 初始化 RapidOCR（实测 3.4 秒一次）。现在直接在本进程用缓存的 OCR
    # 引擎（第一次加载模型，之后每次约 0.5 秒）。
    if not dry_run:
        import win32gui

        from jx3auto.core.capture import grab_window
        from jx3auto.core.window import ensure_foreground, find_window
        from jx3auto.features.flight.keyclient import KeyClient

        info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
        keys = KeyClient()

    for item in texts:
        if isinstance(item, dict):
            text = str(item.get("text", ""))
            region_str = str(item.get("region", "") or "")
        else:
            text = str(item)
            region_str = ""
        print(f"  → 点击「{text}」")
        if dry_run:
            continue
        region = None
        if region_str:
            region = tuple(int(v) for v in region_str.split(","))
        ensure_foreground(info.hwnd)
        time.sleep(0.25)
        center = _find_text_best(grab_window(info), text, region)
        if center is None:
            print(f"  ✗ 没找到「{text}」")
            return 3
        cx, cy = center
        sx, sy = win32gui.ClientToScreen(info.hwnd, (cx, cy))
        keys.click(sx, sy)
        print(f"  → 已点击 客户区({cx}, {cy}) → 屏幕({sx}, {sy})")
        time.sleep(0.4)
    return 0


def click_templates(items: list, dry_run: bool = False) -> int:
    """依次做模板匹配点击（例如追踪栏里的任务物品图标），支持重试。

    喂龟实测：第一次点经常落空（追踪栏刚刷新/图标还没就绪），第二次才成功。
    所以默认重试 3 次、每次间隔 1.5 秒——点不到不该让整条链失败。
    """
    if not dry_run:
        import win32gui

        from jx3auto.core.capture import grab_window
        from jx3auto.core.run import resolve_template
        from jx3auto.core.vision import best_match, load_template
        from jx3auto.core.window import ensure_foreground, find_window
        from jx3auto.features.flight.keyclient import KeyClient

        info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
        keys = KeyClient()

    for item in items:
        if isinstance(item, dict):
            template = str(item.get("template", ""))
            region = str(item.get("region", "") or "")
            tries = max(1, int(item.get("tries", 3) or 3))
            button = str(item.get("button", "left") or "left").lower()
        else:
            template, region, tries = str(item), "", 3
            button = "left"
        code = 1
        for attempt in range(1, tries + 1):
            print(f"  → 模板点击「{template}」（第 {attempt}/{tries} 次）")
            if dry_run:
                code = 0
                break
            path = resolve_template(ROOT / "templates", template)
            if path is None or not Path(path).exists():
                print(f"  ✗ 找不到模板：templates/{template}.png")
                return 2
            tpl = load_template(path)
            ensure_foreground(info.hwnd)
            time.sleep(0.25)
            frame = grab_window(info)
            offset = (0, 0)
            if region:
                x, y, w, h = (int(v) for v in region.split(","))
                frame = frame[y : y + h, x : x + w]
                offset = (x, y)
            match = best_match(frame, tpl, 0.85)
            if match is None:
                print(f"  ✗ 没匹配到「{template}」")
                code = 3
                time.sleep(1.5)
                continue
            cx = int(match.center[0]) + offset[0]
            cy = int(match.center[1]) + offset[1]
            sx, sy = win32gui.ClientToScreen(info.hwnd, (cx, cy))
            if button == "right":
                keys.right_click(sx, sy)
            else:
                keys.click(sx, sy)
            label = "右键" if button == "right" else "左键"
            print(f"  → 找到「{template}」score={match.score:.2f} 客户区({cx}, {cy}) {label}")
            time.sleep(0.4)
            code = 0
            break
        if code != 0:
            print(f"  ✗ 点了 {tries} 次都没匹配到「{template}」")
            return code
    return 0


def click_points(points: list, dry_run: bool = False) -> int:
    """按屏幕绝对坐标点击（例如九宫格拼图的格子）。"""
    from jx3auto.features.flight.keyclient import KeyClient

    keys = KeyClient()
    if not keys.ping():
        print("  ✗ 按键服务无响应")
        return 2
    for item in points:
        if isinstance(item, dict):
            x, y = int(item.get("x", 0)), int(item.get("y", 0))
            wait = float(item.get("wait_s", 0.8))
        else:
            x, y = int(item[0]), int(item[1])
            wait = 0.8
        print(f"  → 点击屏幕 ({x},{y})")
        if dry_run:
            continue
        keys.click(x, y)
        time.sleep(wait)
    return 0


def press_keys(keys_list: list, dry_run: bool = False) -> int:
    """按若干个键（例如 f 打开对话、esc 关面板）。"""
    from jx3auto.features.flight.keyclient import KeyClient

    keys = KeyClient()
    if not keys.ping():
        print("  ✗ 按键服务无响应")
        return 2
    for item in keys_list:
        key = str(item if not isinstance(item, dict) else item.get("key", ""))
        wait = 0.6 if not isinstance(item, dict) else float(item.get("wait_s", 0.6))
        print(f"  → 按键「{key}」")
        if dry_run:
            continue
        keys.press(key, hold_ms=80)
        time.sleep(wait)
    return 0


def wait_quest_complete(timeout_s: float, dry_run: bool = False) -> int:
    """等任务追踪栏出现「可交/复命」——任务真做完才往下走（替固定等待）。

    2026-12-24 实测：固定 wait_s 13 秒时，抄碑读条后弹了过场对话，
    任务其实没做完就直接飞回去了。这里按追踪栏文字判断，不够就等满再失败。
    """
    print(f"  → 等任务完成（最多 {timeout_s:.0f} 秒，看追踪栏「可交/复命」）")
    if dry_run:
        return 0
    from jx3auto.core.capture import grab_window
    from jx3auto.core.ocr import ocr_texts
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    started = time.time()
    while time.time() - started < timeout_s:
        ensure_foreground(info.hwnd)
        frame = grab_window(info)
        if any("可交" in t or "复命" in t for t, _ in ocr_texts(frame, (2050, 780, 520, 210))):
            print(f"  → 追踪栏已显示可交（等了 {time.time() - started:.1f} 秒）")
            return 0
        time.sleep(2.0)
    print(f"  ✗ 等了 {timeout_s:.0f} 秒追踪栏还没显示「可交/复命」，任务可能没做完")
    return 4


def _interact_goal(name: str):
    """找交互名对应的地图坐标（quest_targets 里 interact_name 或键名匹配）。"""
    path = ROOT / "data" / "quest_targets.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    targets = data.get("targets") or {}
    for _, item in targets.items():
        if isinstance(item, dict) and str(item.get("interact_name", "") or "").strip() == name:
            try:
                return float(item["x"]), float(item["y"])
            except (KeyError, TypeError, ValueError):
                return None
    for key, item in targets.items():
        if name in key and isinstance(item, dict):
            try:
                return float(item["x"]), float(item["y"])
            except (KeyError, TypeError, ValueError):
                return None
    return None


def interact_npc(name: str, dry_run: bool = False) -> int:
    """与指定 NPC 对话：先确认右侧交互列表第一条是它，不是就挪一小步/ESC，再按 F。

    2026-12-23 实测：站在柒柒旁边时右侧列表第一条可能是「山木【F】」，
    按 F 会打开山木的剧情过场（UI 隐藏），后面的「画灵符」就找不到了。
    """
    print(f"  → 与「{name}」对话（先确认交互列表第一条是它）")
    if dry_run:
        return 0
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    from jx3auto.features.flight.keyclient import KeyClient
    from jx3auto.features.nav.interact import ensure_interact_target, make_nudge

    keys = KeyClient()
    if not keys.ping():
        print("  ✗ 按键服务无响应")
        return 2
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.3)
    goal = _interact_goal(name)
    toward = None
    if goal is not None:
        toward = make_nudge(lambda: grab_window(info), keys, goal[0], goal[1])
    if not ensure_interact_target(lambda: grab_window(info), keys, name, toward=toward):
        print(f"  ✗ 交互列表第一条不是「{name}」，不按 F")
        return 3
    keys.press("f", hold_ms=80)
    time.sleep(1.0)
    print(f"  → 已与「{name}」对话")
    return 0


def run_step(index: int, step: dict, dry_run: bool = False) -> int:
    """跑一步，返回退出码。"""
    route = str(step.get("route", "") or "")
    goto_target = str(step.get("goto", "") or "")
    goto_rounds = int(step.get("goto_rounds", 0) or 0)
    goto_path = str(step.get("goto_path", "") or "")
    goto_no_interact = bool(step.get("no_interact", False))
    snow = step.get("clear_snow")
    walk_target = str(step.get("walk_target", "") or "")
    walk_via = str(step.get("via", "") or "")
    wait_s = float(step.get("wait_s", 0) or 0)
    wait_complete = float(step.get("wait_complete", 0) or 0)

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

    if goto_target:
        cmd = [sys.executable, str(ROOT / "tools" / "goto_point.py"),
               "--target", goto_target]
        if goto_rounds > 0:
            cmd += ["--rounds", str(goto_rounds)]
        if goto_path:
            cmd += ["--path", goto_path]
        if goto_no_interact:
            cmd += ["--no-interact"]
        print(f"  → 走向「{goto_target}」")
        if not dry_run:
            result = subprocess.run(cmd, cwd=str(ROOT))
            if result.returncode != 0:
                print(f"  ✗ 走不到「{goto_target}」（退出码 {result.returncode}），链在这里停下")
                return result.returncode
        time.sleep(0.3)

    if snow:
        cmd = [sys.executable, str(ROOT / "tools" / "clear_snow_patrol.py")]
        if isinstance(snow, dict):
            if snow.get("points"):
                cmd += ["--points", str(snow["points"])]
            if snow.get("need"):
                cmd += ["--need", str(snow["need"])]
            if snow.get("dwell"):
                cmd += ["--dwell", str(snow["dwell"])]
        print("  → 巡航扫雪")
        if not dry_run:
            result = subprocess.run(cmd, cwd=str(ROOT))
            if result.returncode != 0:
                print(f"  ✗ 扫雪没扫完（退出码 {result.returncode}），链在这里停下")
                return result.returncode
        time.sleep(0.3)

    clicks = step.get("click_text") or []
    if clicks:
        code = click_texts(clicks, dry_run=dry_run)
        if code != 0:
            return code

    templates = step.get("click_template") or []
    if templates:
        code = click_templates(templates, dry_run=dry_run)
        if code != 0:
            return code

    keys_list = step.get("press_keys") or []
    if keys_list:
        code = press_keys(keys_list, dry_run=dry_run)
        if code != 0:
            return code

    interact = str(step.get("interact", "") or "")
    if interact:
        code = interact_npc(interact, dry_run=dry_run)
        if code != 0:
            return code

    points = step.get("click_points") or []
    if points:
        code = click_points(points, dry_run=dry_run)
        if code != 0:
            return code

    if route:
        print(f"  → 回放 {route}" + (f"，落地后走向「{walk_target}」" if walk_target else ""))
        result = subprocess.run(cmd, cwd=str(ROOT))
        if result.returncode != 0:
            print(f"  ✗ 回放失败（退出码 {result.returncode}），链在这里停下")
            return result.returncode

    if wait_complete > 0:
        code = wait_quest_complete(wait_complete, dry_run=dry_run)
        if code != 0:
            return code

    if wait_s > 0:
        print(f"  → 等 {wait_s:.0f} 秒（进度条/对话）")
        if not dry_run:
            time.sleep(wait_s)
    return 0


def _record_timing(chain_name: str, index: int, step: dict, elapsed: float, code: int) -> None:
    """把每一步的用时追加到 debug/chain_timing.jsonl，方便事后复盘。"""
    try:
        out = ROOT / "debug" / "chain_timing.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "chain": chain_name,
            "step": index,
            "elapsed_s": round(elapsed, 2),
            "code": code,
            "route": step.get("route", ""),
            "walk_target": step.get("walk_target", ""),
            "click_text": [c.get("text", "") for c in (step.get("click_text") or [])],
            "interact": step.get("interact", ""),
            "clear_snow": bool(step.get("clear_snow")),
            "wait_s": step.get("wait_s", 0),
            "wait_complete": step.get("wait_complete", 0),
        }
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        pass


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
    chain_started = time.monotonic()
    for index in range(start, len(steps) + 1):
        print(f"[{index}/{len(steps)}]")
        step_started = time.monotonic()
        code = run_step(index, steps[index - 1], dry_run=args.dry_run)
        elapsed = time.monotonic() - step_started
        if code != 0:
            print(f"  ✗ 第 {index} 步失败（用时 {elapsed:.1f}s）")
            _record_timing(args.chain, index, steps[index - 1], elapsed, code)
            return code
        print(f"  ✓ 第 {index} 步完成（用时 {elapsed:.1f}s）\n")
        _record_timing(args.chain, index, steps[index - 1], elapsed, code)

    print(f"链「{chain.get('name', args.chain)}」全部完成（总用时 {time.monotonic() - chain_started:.1f}s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
