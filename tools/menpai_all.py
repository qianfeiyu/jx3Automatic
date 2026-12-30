#!/usr/bin/env python
"""门派日常总链：神行点 → 任务板接勤修不辍 → 飞柒柒 → 按对话自动挑子任务链 → 3/3 → 交总任务。

子任务每天随机（读碑/扫雪/喂龟/静坐/写符/若兰），所以这条总链不是纯 JSON，
而是在柒柒对话里 OCR 认出今天给的是哪个子任务，再跑对应的子链（`data/chains/*.json`）。

日志（随时可以看）：
  - 每次运行：debug/menpai_runs/<时间>/run.log —— 带时间戳，子进程输出原样写入
  - 最新一份：debug/menpai_all.log
  - 当前状态：debug/menpai_all_state.json（阶段、子任务、状态、错误）
  - 决策截图：debug/menpai_runs/<时间>/*.png

用法：
    python tools/menpai_all.py --dry-run
    python tools/menpai_all.py
    python tools/menpai_all.py --skip-open   # 已经站在柒柒处、勤修已接时用
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "tools"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

DIALOG_REGION = (20, 80, 760, 720)
TRACKER_REGION = (2050, 780, 520, 340)
_ANGLE_NAMEPLATE = re.compile(r"<[^<>]*>")
ROUTE_CHAIN = ROOT / "tools" / "route_chain.py"
KEY_SERVER_CTL = ROOT / "tools" / "keyserver_ctl.py"

# 关键词 → 子任务链（从第几步开始跑）。most have steps 1-3 already done
# (任务板接勤修 + 飞柒柒 + 接子任务)，所以从第 4 步接着跑。
# ruolan 链没有前面那三步，从第 1 步开始，而且链里不带交任务，handin=True 时总链补交。
SUBQUESTS = [
    {"keyword": "砚墨拓临", "chain": "menpai_beiwen", "start": 4, "label": "读碑"},
    {"keyword": "一夜袭风", "chain": "menpai_snow", "start": 4, "label": "扫雪"},
    {"keyword": "沁芳诱灵", "chain": "menpai_wugui", "start": 4, "label": "喂龟"},
    {"keyword": "东来紫气", "chain": "menpai_ziqi", "start": 4, "label": "静坐"},
    {"keyword": "灵笔挥毫", "chain": "menpai_fujian", "start": 4, "label": "写符"},
    {"keyword": "若兰逝处", "chain": "ruolan", "start": 1, "label": "若兰", "handin": True},
]


class RunLog:
    """把带时间戳的日志同时写到运行目录和最新日志文件，并维护 state.json。"""

    def __init__(self, root: Path | None = None, latest: Path | None = None) -> None:
        root = Path(root) if root is not None else ROOT
        base = root / "debug"
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.dir = base / "menpai_runs" / stamp
        self.dir.mkdir(parents=True, exist_ok=True)
        self.run_path = self.dir / "run.log"
        self.latest_path = Path(latest) if latest is not None else base / "menpai_all.log"
        self.latest_path.parent.mkdir(parents=True, exist_ok=True)
        self.latest_path.write_text("", encoding="utf-8")
        self.state_path = self.dir / "state.json"
        self.latest_state = base / "menpai_all_state.json"
        self.state = {
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "running",
            "phase": "初始化",
            "subquests": [],
            "rounds": [],
            "error": "",
            "run_dir": str(self.dir),
        }
        self._write_state()

    def log(self, message: str = "") -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {message}" if message else ""
        print(line, flush=True)
        for path in (self.run_path, self.latest_path):
            try:
                with path.open("a", encoding="utf-8") as handle:
                    handle.write(line + "\n")
            except OSError:
                pass

    def _write_state(self) -> None:
        text = json.dumps(self.state, ensure_ascii=False, indent=2)
        for path in (self.state_path, self.latest_state):
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            except OSError:
                pass

    def set_state(self, **fields) -> None:
        self.state.update(fields)
        self._write_state()

    def save_frame(self, name: str, frame) -> str:
        try:
            import cv2

            path = self.dir / name
            cv2.imwrite(str(path), frame)
            return str(path)
        except Exception:  # noqa: BLE001
            return ""


def run_child(log: RunLog, cmd: list) -> int:
    """跑子进程，把它的 stdout/stderr 逐行写进日志，返回退出码。

    2026-12-26：子进程 stdout 接管道时是块缓冲，子链 100 多秒的输出会憋成
    一大坨、每行都盖上「退出那一刻」的时间戳（看着像卡住了）。强制 -u 让
    每一行实时写进日志，方便随时看进度。
    """
    parts = [str(part) for part in cmd]
    if parts and "python" in Path(parts[0]).name.lower() and parts[1:2] != ["-u"]:
        parts.insert(1, "-u")
    log.log("  $ " + " ".join(parts))
    started = time.monotonic()
    proc = subprocess.Popen(
        parts,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        text = line.rstrip("\n")
        if text:
            log.log("    " + text)
    code = proc.wait()
    log.log(f"  → 退出码 {code}（用时 {time.monotonic() - started:.1f} 秒）")
    return code


def grab():
    """抓当前游戏客户区帧；返回 (窗口信息, frame)。"""
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_game_window

    info = find_game_window()
    ensure_foreground(info.hwnd)
    time.sleep(0.15)
    return info, grab_window(info)


def read_lines(frame, region) -> list:
    from jx3auto.core.ocr import ocr_texts

    return list(ocr_texts(frame, region))


def parse_progress(lines) -> str:
    """从追踪栏 OCR 抓「勤修不辍·纯阳」的 门派修行 X/3 进度，返回如 '2/3'，没有返回 ''。"""
    for text, _center in lines:
        if "门派修行" in text:
            match = re.search(r"(\d+)\s*/\s*(\d+)", text)
            if match:
                return f"{match.group(1)}/{match.group(2)}"
    # 三次都交完后追踪栏不再写「门派修行 X/3」，而是「勤修不辍·纯阳【可交】/ 在纯阳找柒柒交任务」
    joined = " ".join(text for text, _ in lines)
    if "勤修不辍" in joined and ("可交" in joined or "交任务" in joined):
        return "3/3"
    return ""


def detect_subquest(lines):
    """在柒柒对话 OCR 结果里找已知子任务，返回 (条目, 中心点) 或 (None, None)。"""
    for item in SUBQUESTS:
        for text, center in lines:
            if "纯阳" in text and item["keyword"] in text:
                return item, center
    return None, None


def handin_still_pending(lines, keyword: str) -> bool:
    """追踪栏里这条任务还挂着【可交】→ 交任务没成功。

    2026-12-30 实跑：点完「交任务」追踪栏还是「勤修不辍·纯阳【可交】」，
    主人查出原因是任务奖励满了导致提交失败。所以点完必须回读追踪栏校验。
    """
    joined = " ".join(_ANGLE_NAMEPLATE.sub("", str(text)) for text, _ in lines)
    return keyword in joined and "可交" in joined


def dialog_open(lines) -> bool:
    # 2026-12-28 实测：世界里的 NPC 名牌「<纯阳·守卫>」划过左上区域，
    # 其中的「纯阳·」会把 dialog_open 骗成 True → 不按 F 就去点「勤修不辍」→ 失败。
    # 名牌带尖括号，去掉尖括号里的内容再认特征文字。
    joined = " ".join(_ANGLE_NAMEPLATE.sub("", str(text)) for text, _ in lines)
    # 7 步都做完时柒柒对话里只剩「勤修不辍·纯阳」这一条，不再有「纯阳·<子任务>」
    return any(mark in joined for mark in ("接受任务", "交任务", "任务目标", "纯阳·", "勤修不辍"))


def click_text(log: RunLog, info, frame, text: str, region) -> bool:
    from jx3auto.features.flight.keyclient import KeyClient
    import win32gui

    lines = read_lines(frame, region)
    for got, center in lines:
        if text in got:
            keys = KeyClient()
            sx, sy = win32gui.ClientToScreen(info.hwnd, center)
            keys.click(sx, sy)
            log.log(f"  → 点击「{got}」客户区{center} → 屏幕({sx}, {sy})")
            time.sleep(0.6)
            return True
    return False


def interact_qiqi(log: RunLog) -> bool:
    """按 F 和柒柒对话：先确认右侧交互列表第一条是柒柒（不是山木），挪位/ESC 后在按 F。"""
    from jx3auto.features.flight.keyclient import KeyClient
    from jx3auto.features.nav.interact import ensure_interact_target, make_nudge
    import route_chain

    keys = KeyClient()
    if not keys.ping():
        log.log("  ✗ 按键服务无响应")
        return False
    goal = route_chain._interact_goal("柒柒")
    toward = None
    if goal is not None:
        toward = make_nudge(lambda: grab()[1], keys, goal[0], goal[1])
    if not ensure_interact_target(lambda: grab()[1], keys, "柒柒", toward=toward):
        log.log("  ✗ 交互列表第一条不是「柒柒」，不按 F")
        return False
    keys.press("f", hold_ms=80)
    time.sleep(1.0)
    log.log("  → 已按 F 与柒柒对话")
    return True


def ensure_dialog(log: RunLog):
    """确认柒柒对话面板开着，开着/关着都返回 (info, frame, lines)。"""
    info, frame = grab()
    lines = read_lines(frame, DIALOG_REGION)
    if dialog_open(lines):
        return info, frame, lines
    log.log("  对话面板没开 → 与柒柒对话")
    interact_qiqi(log)
    time.sleep(0.5)
    info, frame = grab()
    return info, frame, read_lines(frame, DIALOG_REGION)


def read_progress(log: RunLog) -> str:
    _info, frame = grab()
    lines = read_lines(frame, TRACKER_REGION)
    progress = parse_progress(lines)
    log.log(f"  追踪栏勤修进度：{progress or '未识别'}｜" + " / ".join(t for t, _ in lines[:5]))
    return progress


def accept_subquest(log: RunLog, info, item: dict, center) -> bool:
    from jx3auto.features.flight.keyclient import KeyClient
    import win32gui

    keys = KeyClient()
    sx, sy = win32gui.ClientToScreen(info.hwnd, center)
    keys.click(sx, sy)
    log.log(f"  → 点开任务「{item['keyword']}」客户区{center} → 屏幕({sx}, {sy})")
    time.sleep(0.8)
    info, frame = grab()
    if not click_text(log, info, frame, "接受任务", DIALOG_REGION):
        log.log("  ✗ 没出现「接受任务」按钮，任务可能已经接过或对话状态不对")
        return False
    time.sleep(0.8)
    log.log(f"  → 已接受子任务「{item['label']}」（{item['keyword']}）")
    return True


def handin_subquest(log: RunLog, item: dict) -> bool:
    """补交子任务（ruolan 这种链里不带交任务步骤的用）。"""
    info, frame, _lines = ensure_dialog(log)
    if not click_text(log, info, frame, item["keyword"], DIALOG_REGION):
        log.log(f"  ✗ 对话里没找到「{item['keyword']}」")
        return False
    time.sleep(0.8)
    info, frame = grab()
    if not click_text(log, info, frame, "交任务", DIALOG_REGION):
        log.log("  ✗ 没找到「交任务」")
        return False
    time.sleep(1.2)
    _info, frame = grab()
    lines = read_lines(frame, TRACKER_REGION)
    if handin_still_pending(lines, item["keyword"]):
        time.sleep(1.5)
        _info, frame = grab()
        lines = read_lines(frame, TRACKER_REGION)
    if handin_still_pending(lines, item["keyword"]):
        log.log(f"  ✗ 交任务失败：追踪栏还是「{item['keyword']}【可交】」")
        log.log("    常见原因：任务奖励满了会导致提交失败——请主人清一下背包/奖励空间再交")
        log.log("    追踪栏：" + " | ".join(t for t, _ in lines[:5]))
        return False
    return True


def handin_total(log: RunLog) -> bool:
    """交总任务「勤修不辍·纯阳」：点对话里的勤修不辍 → 点交任务。"""
    info, frame, _lines = ensure_dialog(log)
    if not click_text(log, info, frame, "勤修不辍", DIALOG_REGION):
        log.log("  ✗ 对话里没找到「勤修不辍」")
        return False
    time.sleep(0.8)
    info, frame = grab()
    if not click_text(log, info, frame, "交任务", DIALOG_REGION):
        log.log("  ✗ 没找到「交任务」")
        return False
    time.sleep(1.2)
    _info, frame = grab()
    lines = read_lines(frame, TRACKER_REGION)
    if handin_still_pending(lines, "勤修不辍"):
        time.sleep(1.5)
        _info, frame = grab()
        lines = read_lines(frame, TRACKER_REGION)
    if handin_still_pending(lines, "勤修不辍"):
        log.log("  ✗ 交任务失败：追踪栏还是「勤修不辍·纯阳【可交】」")
        log.log("    常见原因：任务奖励满了会导致提交失败——请主人清一下背包/奖励空间再交")
        log.log("    追踪栏：" + " | ".join(t for t, _ in lines[:5]))
        return False
    return True


def run_round(log: RunLog, round_index: int) -> int:
    log.log(f"===== 第 {round_index} 轮：看柒柒对话 =====")
    log.set_state(phase=f"第{round_index}轮-看对话")
    info, frame, lines = ensure_dialog(log)
    if not dialog_open(lines):
        log.log("  ✗ 柒柒对话没打开")
        log.log("  对话OCR：" + " | ".join(t for t, _ in lines[:10]))
        log.save_frame(f"round{round_index}_no_dialog.png", frame)
        return 5
    item, center = detect_subquest(lines)
    if item is None:
        log.log("  ✗ 对话里没有识别到已知子任务")
        for text, _center in lines:
            log.log("    对话OCR：" + text)
        log.save_frame(f"round{round_index}_unknown.png", frame)
        return 6
    log.log(f"  → 这轮子任务：「{item['label']}」（{item['keyword']}）")
    log.set_state(phase=f"第{round_index}轮-{item['label']}", subquest=item["keyword"])
    if not accept_subquest(log, info, item, center):
        log.save_frame(f"round{round_index}_accept_fail.png", frame)
        return 7
    log.log(f"  → 跑子任务链 {item['chain']}（从第 {item['start']} 步）")
    started = time.monotonic()
    code = run_child(
        log,
        [sys.executable, str(ROUTE_CHAIN), "--chain", item["chain"], "--from", str(item["start"])],
    )
    log.log(f"  子任务链退出码 {code}，用时 {time.monotonic() - started:.1f} 秒")
    log.state["rounds"].append(
        {"round": round_index, "label": item["label"], "chain": item["chain"],
         "code": code, "elapsed_s": round(time.monotonic() - started, 1)}
    )
    log.set_state()
    if code != 0:
        return code
    if item.get("handin"):
        log.log("  → 子链不带交任务，补交一次")
        if not handin_subquest(log, item):
            return 8
    return 0


def dry_run_plan(rounds: int, skip_open: bool) -> str:
    lines = [f"门派日常总链（dry-run，最多 {rounds} 轮）"]
    if not skip_open:
        lines.append("1. route_chain.py --chain menpai（任务板接「勤修不辍」→ 飞柒柒）")
    lines.append("2. 循环：读柒柒对话 OCR → 认子任务 → 点任务名 → 点「接受任务」→ 跑对应子链")
    for item in SUBQUESTS:
        extra = "（子链后补交）" if item.get("handin") else ""
        lines.append(f"   - {item['label']}：{item['keyword']} → {item['chain']} --from {item['start']}{extra}")
    lines.append("3. 追踪栏「门派修行 3/3」→ 点「勤修不辍」→ 点「交任务」")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="门派日常总链（自动识别今天的子任务并依次做完）")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不真跑")
    parser.add_argument("--skip-open", action="store_true",
                        help="跳过开头的「任务板接勤修 + 飞柒柒」（已在柒柒处、已接勤修时用）")
    parser.add_argument("--rounds", type=int, default=3, help="最多做几轮子任务（默认 3）")
    args = parser.parse_args(argv)

    if args.dry_run:
        print(dry_run_plan(args.rounds, args.skip_open))
        return 0

    log = RunLog()
    log.log("门派日常总链启动")
    log.set_state(phase="初始化")
    from jx3auto.features.flight.keyclient import KeyClient

    if not KeyClient().ping():
        log.log("按键服务无响应 → 启动")
        run_child(log, [sys.executable, str(KEY_SERVER_CTL), "start"])
        time.sleep(2.0)
        if not KeyClient().ping():
            log.log("  ✗ 按键服务启动失败")
            log.set_state(status="failed", error="key server")
            return 2

    try:
        if not args.skip_open:
            log.log("== 阶段1：任务板接「勤修不辍」→ 飞柒柒 ==")
            log.set_state(phase="任务板接任务+飞柒柒")
            started = time.monotonic()
            code = run_child(log, [sys.executable, str(ROUTE_CHAIN), "--chain", "menpai"])
            log.log(f"阶段1 退出码 {code}，用时 {time.monotonic() - started:.1f} 秒")
            if code != 0:
                log.set_state(status="failed", error=f"menpai chain exit {code}")
                return code

        for round_index in range(1, args.rounds + 1):
            progress = read_progress(log)
            if progress == "3/3":
                log.log("追踪栏已经 3/3 → 不再做子任务")
                break
            log.set_state(progress=progress)
            code = run_round(log, round_index)
            if code != 0:
                log.log(f"  ✗ 第 {round_index} 轮失败（退出码 {code}），总链停下")
                log.set_state(status="failed", error=f"round {round_index} exit {code}")
                return code
            progress = read_progress(log)
            log.set_state(progress=progress)
            if progress == "3/3":
                break

        progress = read_progress(log)
        if progress != "3/3":
            log.log(f"  ✗ 三轮后追踪栏进度仍是 {progress or '未识别'}，停止")
            log.set_state(status="failed", error=f"progress {progress or 'unknown'}")
            return 9

        log.log("== 阶段3：交总任务「勤修不辍」==")
        log.set_state(phase="交总任务")
        started = time.monotonic()
        if not handin_total(log):
            log.save_frame("handin_total_fail.png", grab()[1])
            log.set_state(status="failed", error="交任务失败：任务还在【可交】（可能任务奖励满了）")
            return 10
        log.log(f"  总任务交完，用时 {time.monotonic() - started:.1f} 秒")
        log.log("== 阶段4：校验 ==")
        time.sleep(1.0)
        info, frame = grab()
        log.save_frame("final.png", frame)
        lines = read_lines(frame, TRACKER_REGION)
        log.log("  收尾追踪栏：" + " | ".join(t for t, _ in lines[:6]))
    finally:
        log.set_state(finished_at=time.strftime("%Y-%m-%d %H:%M:%S"))

    log.log("门派日常总链完成")
    log.set_state(status="done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
