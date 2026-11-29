"""花萼楼每日签到。

流程：右上角灯笼 → 校验「花萼楼」标题 → 点签筒 → 结果「确定」→ 关面板。
（登录后的「热点推送」弹窗已改由登录模块在进世界时关闭。）
游戏是高完整性进程，必须由管理员进程/计划任务运行。

管理员终端里：

    python -m jx3auto huaelou-signin --dry-run
    python -m jx3auto huaelou-signin
"""

from __future__ import annotations

import time
from typing import Any, Callable

import numpy as np

from jx3auto.core.input import ESC
from jx3auto.core.run import (
    Shots,
    TaskResult,
    elevation_error,
    new_run_dir,
    project_root,
    resolve_template,
    wait_for_template,
)
from jx3auto.core.session import GameSession, find_game_window
from jx3auto.core.vision import Match, annotate, best_match, best_match_in_region, load_template


def run(
    config: dict[str, Any],
    dry_run: bool | None = None,
    log: Callable[[str], None] = print,
) -> TaskResult:
    cfg = config.get("huaelou", {})
    if dry_run is None:
        dry_run = bool(cfg.get("dry_run", False))

    threshold = float(cfg.get("threshold", 0.85))
    draw_threshold = float(cfg.get("draw_threshold", 0.80))
    close_threshold = float(cfg.get("close_threshold", 0.85))
    signed_threshold = float(cfg.get("signed_threshold", 0.85))
    entry_wait = float(cfg.get("entry_wait_s", 2.5))
    entry_timeout = float(cfg.get("entry_timeout_s", 5.0))
    entry_retries = max(1, int(cfg.get("entry_retries", 2)))
    result_timeout = float(cfg.get("result_timeout_s", 8.0))
    result_retries = max(1, int(cfg.get("result_retries", 2)))
    draw_wait = float(cfg.get("draw_wait_s", 0.8))
    close_wait = float(cfg.get("close_wait_s", 1.0))
    entry_x = int(cfg.get("entry_x", 2250))
    entry_y = int(cfg.get("entry_y", 62))
    offset_x, offset_y = cfg.get("draw_offset", [557, 423])
    close_region = tuple(cfg.get("close_region", [1100, -90, 360, 140]))
    signed_region = tuple(cfg.get("signed_region", [480, 300, 260, 240]))
    close_fallback_esc = bool(cfg.get("close_fallback_esc", True))

    root = project_root()
    run_dir = new_run_dir(root, "huaelou")
    shots = Shots(run_dir)

    if not dry_run:
        error = elevation_error()
        if error:
            return TaskResult(False, error, run_dir, shots.paths)

    session = GameSession(find_game_window(config.get("window", {})), config.get("input", {}))
    log(f"窗口: {session.describe()}")
    focused = session.focus()
    session.refresh()
    log(f"前台: {'是' if focused else '否'}")
    if not focused and not dry_run:
        return TaskResult(False, "无法把游戏窗口切到前台，已中止", run_dir, shots.paths)

    frame = session.grab()
    shots.save("00_base.png", frame)

    # 登录后的「热点推送」等模态弹窗已在 login 阶段关闭；这里直接签到

    title_tpl = load_template(resolve_template(root, cfg.get("title_template", "huaelou/huaelou_title")))
    result_tpl = load_template(resolve_template(root, cfg.get("result_template", "huaelou/result")))
    draw_tpl = load_template(resolve_template(root, cfg.get("draw_template", "huaelou/draw_box")))
    close_tpl = load_template(resolve_template(root, cfg.get("close_template", "huaelou/close")))
    signed_name = cfg.get("signed_template", "huaelou/signed")
    signed_tpl = load_template(resolve_template(root, signed_name)) if signed_name else None

    def close_panel(reference: np.ndarray | None = None, title: Match | None = None) -> bool:
        """点面板右上角 X 关闭；没命中就用 ESC，最后用「标题消失」校验。"""
        if not bool(cfg.get("click_close", True)):
            return False
        if dry_run:
            return False
        close_frame = reference if reference is not None else session.grab()
        if best_match(close_frame, title_tpl, threshold) is None:
            shots.save("05_closed.png", close_frame)
            return True

        close_match = None
        if title is not None:
            cx, cy = title.center
            region = (
                cx + int(close_region[0]),
                cy + int(close_region[1]),
                int(close_region[2]),
                int(close_region[3]),
            )
            close_match = best_match_in_region(close_frame, close_tpl, region, close_threshold)
        if close_match is None:
            close_match = best_match(close_frame, close_tpl, close_threshold)

        if close_match is not None:
            session.click_match(close_match)
            time.sleep(close_wait)
            closed_frame = session.grab()
            shots.save("05_closed.png", closed_frame)
            if best_match(closed_frame, title_tpl, threshold) is None:
                return True
        else:
            shots.save("04_close_not_found.png", close_frame)

        if not close_fallback_esc:
            return False
        log("未点到关闭按钮，改用 ESC 关闭")
        session.press(ESC)
        time.sleep(close_wait)
        closed_frame = session.grab()
        shots.save("05_closed.png", closed_frame)
        return best_match(closed_frame, title_tpl, threshold) is None

    title = best_match(frame, title_tpl, threshold)
    if title is None:
        if dry_run:
            return TaskResult(True, "[dry-run] 花萼楼未打开，将点击右上角灯笼", run_dir, shots.paths)
        for attempt in range(1, entry_retries + 1):
            log(f"点击灯笼 ({entry_x},{entry_y}) 第 {attempt}/{entry_retries} 次")
            session.click_client(entry_x, entry_y)
            time.sleep(entry_wait)
            title, frame = wait_for_template(
                session, title_tpl, entry_timeout, threshold=threshold, present=True
            )
            if title is not None and frame is not None:
                break
            if attempt < entry_retries:
                time.sleep(0.5)
        if title is None or frame is None:
            shots.save("01_no_huaelou.png", frame if frame is not None else session.grab())
            return TaskResult(False, "点击灯笼后未识别到花萼楼标题", run_dir, shots.paths)
        shots.save("01_huaelou_open.png", annotate(frame, [title], "huaelou"))
    else:
        shots.save("01_already_open.png", annotate(frame, [title], "huaelou"))

    # 结果面板已经开着：今日签过、窗口没关
    result = best_match(frame, result_tpl, threshold)
    if result is not None:
        shots.save("02_result_open.png", annotate(frame, [result], "result"))
        if dry_run:
            return TaskResult(True, "[dry-run] 今日签到已完成，将点「确定」并关闭花萼楼", run_dir, shots.paths)
        if bool(cfg.get("click_result", True)):
            session.click_match(result)
            time.sleep(1.0)
            shots.save("03_result_confirmed.png", session.grab())
        closed = close_panel(title=title)
        message = "今日签到已完成" + ("，已关闭花萼楼" if closed else "（关闭未确认）")
        return TaskResult(True, message, run_dir, shots.paths)

    draw = best_match(frame, draw_tpl, draw_threshold)
    if draw is not None:
        shots.save("02_draw_found.png", annotate(frame, [draw], "draw"))
        draw_x, draw_y = draw.center
    else:
        shots.save("02_no_draw.png", frame)
        # 已签到时签筒会被「运签展示」替代；先确认是不是已签到，别乱点
        signed = None
        if signed_tpl is not None and title is not None:
            cx, cy = title.center
            region = (
                cx + int(signed_region[0]),
                cy + int(signed_region[1]),
                int(signed_region[2]),
                int(signed_region[3]),
            )
            signed = best_match_in_region(frame, signed_tpl, region, signed_threshold)
        if signed is not None:
            shots.save("02_signed.png", annotate(frame, [signed], "signed"))
            if dry_run:
                return TaskResult(True, "[dry-run] 今日已签到，将关闭花萼楼", run_dir, shots.paths)
            closed = close_panel(title=title)
            message = "今日已签到（识别到运签展示）" + ("，已关闭花萼楼" if closed else "（关闭未确认）")
            return TaskResult(True, message, run_dir, shots.paths)
        draw_x = title.center[0] + int(offset_x)
        draw_y = title.center[1] + int(offset_y)
        log(f"签筒模板未命中（阈值 {draw_threshold}），改用标题偏移坐标 ({draw_x},{draw_y})")

    if dry_run:
        return TaskResult(True, f"[dry-run] 花萼楼已打开，将点击签筒 ({draw_x},{draw_y})", run_dir, shots.paths)

    result = None
    result_frame = None
    for attempt in range(1, result_retries + 1):
        log(f"点击签筒 ({draw_x},{draw_y}) 第 {attempt}/{result_retries} 次")
        session.click_client(draw_x, draw_y)
        time.sleep(draw_wait)
        result, result_frame = wait_for_template(
            session, result_tpl, result_timeout, threshold=threshold, present=True
        )
        if result is not None and result_frame is not None:
            break
    if result is None or result_frame is None:
        shots.save("03_no_result.png", result_frame if result_frame is not None else session.grab())
        closed = close_panel(title=title)
        message = "点击签筒后未识别到签到结果，可能今日已签到" + (
            "，已关闭花萼楼" if closed else "（关闭未确认）"
        )
        return TaskResult(False, message, run_dir, shots.paths)
    shots.save("03_result.png", annotate(result_frame, [result], "result"))

    if bool(cfg.get("click_result", True)):
        session.click_match(result)
        time.sleep(1.0)
        shots.save("04_result_confirmed.png", session.grab())

    closed = close_panel(title=title)
    message = "签到成功，已识别签到结果" + ("，已关闭花萼楼" if closed else "（关闭未确认）")
    return TaskResult(True, message, run_dir, shots.paths)
