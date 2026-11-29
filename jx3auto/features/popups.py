"""跨功能共用的登录弹窗处理：定位「热点推送」等模态窗口并关掉。

这些窗口是模态的，开着时点游戏主界面会被它吞掉；它们位置固定、只有内容
（新资料片/外观推送）在变，所以用固定的关闭按钮当锚点。
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from ..core.run import resolve_template
from ..core.session import GameSession
from ..core.vision import annotate, best_match, load_template


@dataclass
class PopupReport:
    found: bool
    closed: bool
    frame: np.ndarray


def close_login_popups(
    session: GameSession,
    root: Path,
    config: dict,
    dry_run: bool,
    save: Callable[[str, np.ndarray], Path],
    log: Callable[[str], None] = print,
) -> PopupReport:
    """若登录弹窗存在则关闭它，返回处理后的最新画面。

    ``save(name, frame)`` 由调用方提供，用来把调试截图存进它自己的运行目录。
    """
    cfg = config.get("popups", {})
    name = cfg.get("template")
    frame = session.grab()
    if not name or not str(name).strip():
        return PopupReport(False, False, frame)

    template = load_template(resolve_template(root, name))
    threshold = float(cfg.get("threshold", 0.88))
    retries = max(1, int(cfg.get("retries", 2)))
    wait_s = float(cfg.get("wait_s", 1.2))

    match = best_match(frame, template, threshold)
    if match is None:
        return PopupReport(False, False, frame)

    save("01_popup_found.png", annotate(frame, [match], "popup"))
    if dry_run:
        return PopupReport(True, False, frame)

    for attempt in range(1, retries + 1):
        current = best_match(frame, template, threshold)
        if current is None:
            break
        log(f"关闭登录弹窗 {current.center} score={current.score:.3f} 第 {attempt}/{retries} 次")
        session.click_match(current)
        time.sleep(wait_s)
        frame = session.grab()
        save(f"02_popup_closed_{attempt}.png", frame)

    closed = best_match(frame, template, threshold) is None
    if closed:
        log("登录弹窗已关闭")
    return PopupReport(True, closed, frame)
