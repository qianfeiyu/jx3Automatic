"""启动器阶段：找到它（必要时从托盘恢复或直接拉起），并判断「可开始 / 更新中」。"""

from __future__ import annotations

import subprocess
import time
from typing import Any, Callable

import numpy as np
import win32gui

from jx3auto.core.run import resolve_template
from jx3auto.core.vision import best_match, load_template
from jx3auto.core.window import WindowInfo, find_window, info_for_hwnd, show_window

SW_SHOW = 5  # win32con.SW_SHOW


def launcher_state(
    frame: np.ndarray,
    tpls: dict[str, Any],
    threshold: float,
) -> str:
    """看这一帧启动器是什么状态：``ready`` / ``updating`` / ``unknown``。"""
    if tpls.get("start_button") is not None and best_match(
        frame, tpls["start_button"], threshold
    ):
        return "ready"
    if tpls.get("updating") is not None and best_match(frame, tpls["updating"], threshold):
        return "updating"
    return "unknown"


def ensure_launcher(
    cfg: dict[str, Any],
    log: Callable[[str], None] = print,
) -> WindowInfo:
    """返回一个可见的启动器窗口；托盘里就恢复，没有就自己拉起来。"""
    login = cfg.get("login", {})
    title = str(login.get("launcher_title", "剑网3系列启动器"))
    exe = str(login.get("launcher_exe", ""))
    timeout = float(login.get("timeouts", {}).get("launcher_s", 120.0))

    info = _find_launcher(title)
    if info is not None:
        if not win32gui.IsWindowVisible(info.hwnd):
            log("启动器在托盘里，恢复窗口")
            show_window(info.hwnd)
            fresh = info_for_hwnd(info.hwnd)
            return fresh or info
        return info

    if not exe:
        raise RuntimeError("配置里没有 login.launcher_exe，无法启动启动器")

    log(f"启动器没开，直接拉起 {exe}")
    subprocess.Popen([exe], cwd=str(__import__("pathlib").Path(exe).parent))
    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(1.0)
        info = _find_launcher(title)
        if info is not None:
            if not win32gui.IsWindowVisible(info.hwnd):
                show_window(info.hwnd)
            return info_for_hwnd(info.hwnd) or info
    raise RuntimeError(f"{timeout:.0f}s 内没等到启动器窗口")


def _find_launcher(title: str) -> WindowInfo | None:
    try:
        return find_window(title_contains=[title], min_client=(600, 400))
    except Exception:  # noqa: BLE001 - 找不到是正常分支
        return None


def load_templates(root, cfg: dict[str, Any]) -> dict[str, np.ndarray]:
    """按配置加载启动器阶段要用的模板（缺失的为 None）。"""
    login = cfg.get("login", {})
    tpls = login.get("templates", {})
    out: dict[str, Any] = {}
    for key in ("start_button", "updating"):
        name = tpls.get(key)
        out[key] = load_template(resolve_template(root, name)) if name else None
    return out
