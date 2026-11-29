"""游戏窗口会话：一个地方负责「抓图」和「按客户区坐标点击」。

客户区坐标 → 屏幕坐标的换算（DWM 物理边界 + DPI）都在这里，功能模块只写
客户区坐标，不用关心窗口在屏幕哪里、是否缩放。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import win32gui

from .capture import grab_window
from .input import click, key_press, mouse_move
from .vision import Match
from .window import WindowInfo, ensure_foreground, find_window, info_for_hwnd, physical_client_rect


def find_game_window(window_cfg: dict[str, Any]) -> WindowInfo:
    """按 config 的 window 段找游戏窗口。"""
    return find_window(
        title_contains=window_cfg.get("title_contains"),
        process_names=window_cfg.get("process_names"),
        min_client=tuple(window_cfg.get("min_client_size", [800, 600])),
    )


@dataclass
class GameSession:
    info: WindowInfo
    input_cfg: dict[str, Any] = field(default_factory=dict)

    def focus(self) -> bool:
        """把游戏切到前台（不会改变窗口大小）。"""
        return ensure_foreground(self.info.hwnd)

    def refresh(self) -> None:
        """窗口可能被移动/改尺寸，重新读一次几何。"""
        fresh = info_for_hwnd(self.info.hwnd)
        if fresh is not None:
            self.info = fresh

    @property
    def origin(self) -> tuple[int, int]:
        left, top, _, _ = physical_client_rect(self.info)
        return left, top

    def grab(self) -> np.ndarray:
        """抓当前客户区画面（BGR）。"""
        return grab_window(self.info)

    def _ensure_focus(self) -> None:
        """点击前确认游戏还在前台，否则合成点击会落到别的窗口上。"""
        try:
            if win32gui.GetForegroundWindow() != self.info.hwnd:
                ensure_foreground(self.info.hwnd)
        except Exception:
            pass

    def click_client(self, x: int, y: int) -> None:
        """按客户区坐标点一下。"""
        self._ensure_focus()
        left, top = self.origin
        click(
            left + int(x),
            top + int(y),
            hold_ms=int(self.input_cfg.get("click_hold_ms", 60)),
            settle_ms=int(self.input_cfg.get("move_settle_ms", 120)),
            restore_cursor=bool(self.input_cfg.get("restore_cursor", True)),
        )

    def click_match(self, match: Match) -> None:
        self.click_client(*match.center)

    def move_client(self, x: int, y: int) -> None:
        """只移动光标（不点击）；有些游戏只认光标在窗口内时发来的热键。"""
        left, top = self.origin
        mouse_move(left + int(x), top + int(y))

    def press(self, key: int) -> None:
        key_press(key)

    def describe(self) -> str:
        return self.info.describe()
