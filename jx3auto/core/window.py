"""Window discovery, client-area geometry and foreground handling."""

from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes
from dataclasses import dataclass

import win32con
import win32gui

from .dpi import AWARENESS  # noqa: F401  (import sets DPI awareness)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


class WindowNotFound(RuntimeError):
    pass


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    process: str
    left: int
    top: int
    width: int
    height: int

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return self.left, self.top, self.width, self.height

    @property
    def area(self) -> int:
        return self.width * self.height

    def describe(self) -> str:
        return (
            f"hwnd=0x{self.hwnd:X} pid={self.pid} process={self.process or '?'} "
            f"client={self.width}x{self.height}+{self.left}+{self.top} title={self.title!r}"
        )


def _process_name(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
    finally:
        kernel32.CloseHandle(handle)
    return ""


def info_for_hwnd(hwnd: int) -> WindowInfo | None:
    if not win32gui.IsWindow(hwnd):
        return None
    title = win32gui.GetWindowText(hwnd)
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        left, top = win32gui.ClientToScreen(hwnd, (0, 0))
        _, _, width, height = win32gui.GetClientRect(hwnd)
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    return WindowInfo(
        hwnd=hwnd,
        title=title,
        pid=int(pid.value),
        process=_process_name(int(pid.value)),
        left=int(left),
        top=int(top),
        width=int(width),
        height=int(height),
    )


def list_windows(min_client: tuple[int, int] = (50, 50), visible_only: bool = True) -> list[WindowInfo]:
    """All top-level windows with a title and a usable client area."""
    found: list[WindowInfo] = []

    def callback(hwnd: int, _extra: object) -> bool:
        if visible_only and not win32gui.IsWindowVisible(hwnd):
            return True
        if not win32gui.GetWindowText(hwnd):
            return True
        info = info_for_hwnd(hwnd)
        if info and info.width >= min_client[0] and info.height >= min_client[1]:
            found.append(info)
        return True

    win32gui.EnumWindows(callback, None)
    found.sort(key=lambda item: item.area, reverse=True)
    return found


def _normalize_process(name: str) -> str:
    value = (name or "").strip().casefold()
    return value[:-4] if value.endswith(".exe") else value


def _match_score(
    info: WindowInfo,
    title_contains: list[str] | None,
    process_names: list[str] | None,
) -> int:
    """2 = process match, 1 = title-only match, 0 = no match."""
    title_hit = False
    process_hit = False
    if title_contains:
        title = info.title.casefold()
        title_hit = any(needle.casefold() in title for needle in title_contains if needle)
    if process_names:
        names = {_normalize_process(name) for name in process_names if name}
        process_hit = _normalize_process(info.process) in names
    if title_contains or process_names:
        return (2 if process_hit else 0) + (1 if title_hit else 0)
    return 1


def find_window(
    title_contains: list[str] | None = None,
    process_names: list[str] | None = None,
    hwnd: int | None = None,
    min_client: tuple[int, int] = (50, 50),
) -> WindowInfo:
    """Find the best matching window.

    Title matches win over process matches; among matches the largest client
    area wins (usually the game over overlays/launchers).
    """
    if hwnd is not None:
        info = info_for_hwnd(hwnd)
        if info is None:
            raise WindowNotFound(f"hwnd 0x{hwnd:X} is not a usable window")
        return info

    scored: list[tuple[int, WindowInfo]] = []
    for info in list_windows(min_client=min_client):
        score = _match_score(info, title_contains, process_names)
        if score > 0:
            scored.append((score, info))
    candidates = scored
    if not candidates:
        sample = "\n".join(f"  - {w.describe()}" for w in list_windows(min_client=(1, 1))[:25])
        raise WindowNotFound(
            "no window matched title_contains=%r process_names=%r\n"
            "visible windows:\n%s" % (title_contains, process_names, sample or "  (none)")
        )
    candidates.sort(key=lambda item: (item[0], item[1].area), reverse=True)
    return candidates[0][1]


GAME_PROCESS_NAMES = ("JX3ClientX64.exe", "JX3Client.exe")
GAME_TITLE_HINTS = ("剑网3", "剑侠情缘", "JX3Client")


def find_game_window() -> WindowInfo:
    """找游戏窗口：优先按进程名匹配，避免抓到标题里带「剑网3」的浏览器/播放器。

    2026-12-28：按键服务启动时浏览器正打开一个标题含「剑网3」的 B 站页面，
    find_window(title_contains=...) 选中了浏览器窗口，之后所有按键都发给了
    浏览器（日志里 press 全为 前台=False），角色在原地乱转。
    """
    return find_window(
        title_contains=list(GAME_TITLE_HINTS),
        process_names=list(GAME_PROCESS_NAMES),
    )


def dwm_frame(hwnd: int) -> tuple[int, int, int, int] | None:
    """Physical window frame (DWM extended bounds), unaffected by DPI virtualization."""
    rect = wintypes.RECT()
    try:
        result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)
        )
    except Exception:
        return None
    if result != 0:
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def physical_client_rect(info: WindowInfo) -> tuple[int, int, int, int]:
    """Client rect in physical pixels.

    Some games report logical client coordinates (e.g. 2048x1080 on a
    2560x1350 surface at 125%). DWM gives the physical frame; when it differs
    from the reported client width, scale by the window DPI.
    """
    frame = dwm_frame(info.hwnd)
    scale = 1.0
    if frame is not None and info.width > 0:
        frame_width = frame[2] - frame[0]
        if abs(frame_width - info.width) > 4:
            dpi = ctypes.windll.user32.GetDpiForWindow(info.hwnd)
            if dpi and dpi > 0:
                scale = dpi / 96.0
    left = int(round(info.left * scale))
    top = int(round(info.top * scale))
    width = int(round(info.width * scale))
    height = int(round(info.height * scale))
    return left, top, width, height


def set_topmost(hwnd: int, enabled: bool) -> None:
    """Pin/unpin a window above normal windows (helps borderless games)."""
    insert_after = -1 if enabled else -2  # HWND_TOPMOST / HWND_NOTOPMOST
    ctypes.windll.user32.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, 0x0001 | 0x0002)


def show_window(hwnd: int) -> bool:
    """把隐藏或最小化的窗口弄回可见（启动器常驻托盘时用）。返回最终是否可见。"""
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.2)
    elif not win32gui.IsWindowVisible(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        time.sleep(0.2)
    return bool(win32gui.IsWindowVisible(hwnd))


def ensure_foreground(hwnd: int, timeout_s: float = 1.5, restore_minimized: bool = True) -> bool:
    """Focus the window without changing its size.

    A borderless game is often a maximized window; ShowWindow(SW_RESTORE)
    would un-maximize it to windowed. Only restore when it is truly minimized.
    """
    if win32gui.IsIconic(hwnd):
        if not restore_minimized:
            return False
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.2)
    if win32gui.GetForegroundWindow() == hwnd:
        return True

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    current_thread = kernel32.GetCurrentThreadId()
    target_thread = user32.GetWindowThreadProcessId(hwnd, None)
    foreground = user32.GetForegroundWindow()
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0

    attached: list[int] = []
    for thread in {foreground_thread, target_thread}:
        if thread and thread != current_thread:
            if user32.AttachThreadInput(current_thread, thread, True):
                attached.append(thread)
    try:
        # No ShowWindow(SW_RESTORE) here: it can shrink a maximized game.
        # HWND_TOP, no move/resize, show
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        user32.SetActiveWindow(hwnd)
        user32.SetFocus(hwnd)
    except Exception:
        pass
    finally:
        for thread in attached:
            user32.AttachThreadInput(current_thread, thread, False)

    deadline = time.time() + max(0.0, timeout_s)
    while time.time() < deadline:
        if user32.GetForegroundWindow() == hwnd:
            return True
        time.sleep(0.05)
    return user32.GetForegroundWindow() == hwnd
