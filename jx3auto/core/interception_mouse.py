"""Interception 驱动鼠键注入（驱动层，绕开 raw input 对注入的过滤）。

前提：安装 Interception 驱动（tools/interception/.../install-interception.exe /install）
并**重启**；驱动是鼠标/键盘的 Upper Filter，重启后生效。调用需要管理员。

用法::

    from jx3auto.core.interception_mouse import InterceptionMouse

    with InterceptionMouse() as mouse:
        mouse.right_drag(dx=600)     # 按住右键向右拖 600 像素（转向）
"""

from __future__ import annotations

import ctypes
import time
from pathlib import Path

from .run import project_root

DEFAULT_DLL = project_root() / "tools" / "interception" / "Interception" / "library" / "x64" / "interception.dll"

# interception.h：INTERCEPTION_MOUSE(index) = INTERCEPTION_MAX_KEYBOARD + index + 1 = 10 + 1 + 1 = 12
INTERCEPTION_MOUSE = lambda index: 10 + int(index) + 1  # noqa: E731

# state 字段（与 MOUSEINPUT 的按钮位一致）
INTERCEPTION_MOUSE_LEFT_BUTTON_DOWN = 0x001
INTERCEPTION_MOUSE_LEFT_BUTTON_UP = 0x002
INTERCEPTION_MOUSE_RIGHT_BUTTON_DOWN = 0x004
INTERCEPTION_MOUSE_RIGHT_BUTTON_UP = 0x008
INTERCEPTION_MOUSE_MIDDLE_BUTTON_DOWN = 0x010
INTERCEPTION_MOUSE_MIDDLE_BUTTON_UP = 0x020
INTERCEPTION_MOUSE_WHEEL = 0x400
INTERCEPTION_MOUSE_HWHEEL = 0x800

# flags 字段
INTERCEPTION_MOUSE_MOVE_RELATIVE = 0x000
INTERCEPTION_MOUSE_MOVE_ABSOLUTE = 0x001


class InterceptionMouseStroke(ctypes.Structure):
    _fields_ = [
        ("state", ctypes.c_ushort),
        ("flags", ctypes.c_ushort),
        ("rolling", ctypes.c_short),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("information", ctypes.c_uint),
    ]


class InterceptionUnavailable(RuntimeError):
    """驱动没装/没生效/没权限。"""


class InterceptionMouse:
    def __init__(self, dll_path: str | Path | None = None) -> None:
        if dll_path:
            path = Path(dll_path)
            self.dll_path = path if path.is_absolute() else project_root() / path
        else:
            self.dll_path = DEFAULT_DLL
        self._dll = None
        self._ctx = None

    def open(self) -> bool:
        if self._ctx is not None:
            return True
        if not self.dll_path.is_file():
            raise InterceptionUnavailable(f"interception.dll 不存在: {self.dll_path}")
        try:
            dll = ctypes.WinDLL(str(self.dll_path))
        except OSError as error:
            raise InterceptionUnavailable(f"加载 interception.dll 失败: {error}") from error

        dll.interception_create_context.restype = ctypes.c_void_p
        dll.interception_destroy_context.argtypes = [ctypes.c_void_p]
        dll.interception_destroy_context.restype = None
        dll.interception_send.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ushort,
            ctypes.POINTER(InterceptionMouseStroke),
            ctypes.c_uint,
        ]
        dll.interception_send.restype = ctypes.c_int

        ctx = dll.interception_create_context()
        if not ctx:
            raise InterceptionUnavailable("interception_create_context 失败：驱动没装好/没重启/没管理员权限")
        # 纯注入：默认过滤器就是「不拦截」，不需要 set_filter
        self._dll = dll
        self._ctx = ctx
        return True

    def close(self) -> None:
        if self._ctx is not None and self._dll is not None:
            self._dll.interception_destroy_context(self._ctx)
        self._ctx = None
        self._dll = None

    def __enter__(self) -> "InterceptionMouse":
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def send(self, strokes: list[InterceptionMouseStroke]) -> int:
        if not strokes:
            return 0
        array = (InterceptionMouseStroke * len(strokes))(*strokes)
        return int(self._dll.interception_send(self._ctx, INTERCEPTION_MOUSE(1), array, len(strokes)))

    def move(self, dx: int, dy: int = 0, state: int = 0) -> int:
        """相对移动；state 是当前按住的按钮位。"""
        return self.send([InterceptionMouseStroke(state, INTERCEPTION_MOUSE_MOVE_RELATIVE, 0, int(dx), int(dy), 0)])

    def drag(self, button: str, dx: int, dy: int = 0, steps: int = 20, step_ms: int = 15) -> None:
        """按住指定鼠标键拖动 (dx, dy)。

        right = 转向（会带动角色朝向）；left = 只转视角（不改变角色朝向）；middle 同理。
        """
        down, up = {
            "left": (INTERCEPTION_MOUSE_LEFT_BUTTON_DOWN, INTERCEPTION_MOUSE_LEFT_BUTTON_UP),
            "right": (INTERCEPTION_MOUSE_RIGHT_BUTTON_DOWN, INTERCEPTION_MOUSE_RIGHT_BUTTON_UP),
            "middle": (INTERCEPTION_MOUSE_MIDDLE_BUTTON_DOWN, INTERCEPTION_MOUSE_MIDDLE_BUTTON_UP),
        }[button.lower()]
        steps = max(1, int(steps))
        self.send([InterceptionMouseStroke(down, 0, 0, 0, 0, 0)])
        time.sleep(0.05)
        acc_x = 0.0
        acc_y = 0.0
        for i in range(steps):
            target_x = dx * (i + 1) / steps
            target_y = dy * (i + 1) / steps
            mx = int(round(target_x - acc_x))
            my = int(round(target_y - acc_y))
            if mx or my:
                self.move(mx, my, state=down)
            acc_x += mx
            acc_y += my
            time.sleep(max(0, int(step_ms)) / 1000.0)
        self.send([InterceptionMouseStroke(up, 0, 0, 0, 0, 0)])

    def right_drag(self, dx: int, dy: int = 0, steps: int = 20, step_ms: int = 15) -> None:
        """按住右键拖动 (dx, dy)：剑三转向。dx>0 右转。"""
        self.drag("right", dx, dy, steps, step_ms)

    def left_drag(self, dx: int, dy: int = 0, steps: int = 20, step_ms: int = 15) -> None:
        """按住左键拖动 (dx, dy)：只转视角，不改变角色朝向。"""
        self.drag("left", dx, dy, steps, step_ms)

    def wheel(self, rolling: int, times: int = 1, gap_ms: int = 40) -> None:
        """滚轮：rolling>0 向上，<0 向下（每次 120）。"""
        for _ in range(max(0, int(times))):
            self.send([InterceptionMouseStroke(INTERCEPTION_MOUSE_WHEEL, 0, int(rolling), 0, 0, 0)])
            time.sleep(max(0, int(gap_ms)) / 1000.0)
