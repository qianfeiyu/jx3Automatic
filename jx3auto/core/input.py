"""SendInput-based mouse and keyboard injection (no third-party driver)."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.windll.user32

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_WHEEL = 0x0800

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

ESC = 0x1B

# 窗口消息投递（游戏会过滤 SendInput 键盘，但接受 WM_CHAR，实测有效）
WM_KEYDOWN = 0x0100
WM_CHAR = 0x0102
VK_BACK = 0x08

ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _send(*inputs: INPUT) -> None:
    if not inputs:
        return
    array = (INPUT * len(inputs))(*inputs)
    sent = user32.SendInput(len(inputs), ctypes.byref(array), ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise ctypes.WinError(ctypes.get_last_error())


def virtual_screen() -> tuple[int, int, int, int]:
    """Virtual desktop bounds in physical pixels: x, y, width, height."""
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


def cursor_position() -> tuple[int, int]:
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return int(point.x), int(point.y)


def _absolute_mouse_input(x: int, y: int, flags: int) -> INPUT:
    vx, vy, vw, vh = virtual_screen()
    nx = int(round((x - vx) * 65535 / max(1, vw - 1)))
    ny = int(round((y - vy) * 65535 / max(1, vh - 1)))
    nx = max(0, min(65535, nx))
    ny = max(0, min(65535, ny))
    return INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=nx,
            dy=ny,
            mouseData=0,
            dwFlags=flags | MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=0,
        ),
    )


def mouse_move(x: int, y: int, settle_ms: int = 0) -> None:
    _send(_absolute_mouse_input(x, y, 0))
    if settle_ms > 0:
        time.sleep(settle_ms / 1000.0)


def click(
    x: int,
    y: int,
    hold_ms: int = 60,
    settle_ms: int = 120,
    restore_cursor: bool = True,
) -> None:
    """Left click at absolute screen coordinates."""
    previous = cursor_position() if restore_cursor else None
    mouse_move(x, y, settle_ms=settle_ms)
    _send(_absolute_mouse_input(x, y, MOUSEEVENTF_LEFTDOWN))
    time.sleep(max(1, hold_ms) / 1000.0)
    _send(_absolute_mouse_input(x, y, MOUSEEVENTF_LEFTUP))
    if previous is not None:
        time.sleep(0.03)
        mouse_move(previous[0], previous[1])


def right_click(
    x: int,
    y: int,
    hold_ms: int = 60,
    settle_ms: int = 120,
    restore_cursor: bool = True,
) -> None:
    """Right click at absolute screen coordinates."""
    previous = cursor_position() if restore_cursor else None
    mouse_move(x, y, settle_ms=settle_ms)
    _send(_absolute_mouse_input(x, y, MOUSEEVENTF_RIGHTDOWN))
    time.sleep(max(1, hold_ms) / 1000.0)
    _send(_absolute_mouse_input(x, y, MOUSEEVENTF_RIGHTUP))
    if previous is not None:
        time.sleep(0.03)
        mouse_move(previous[0], previous[1])


def wheel(delta: int = -120, times: int = 1, gap_ms: int = 60) -> None:
    """滚轮；delta<0 向下（地图缩小 / 列表下翻）。"""
    data = ctypes.c_uint32(int(delta)).value
    for _ in range(max(0, int(times))):
        _send(INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, data, MOUSEEVENTF_WHEEL, 0, 0)))
        time.sleep(max(0, int(gap_ms)) / 1000.0)


def _relative_mouse_input(dx: int, dy: int) -> INPUT:
    return INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            dx=int(dx),
            dy=int(dy),
            mouseData=0,
            dwFlags=MOUSEEVENTF_MOVE,
            time=0,
            dwExtraInfo=0,
        ),
    )


def right_drag(
    dx: int,
    dy: int = 0,
    steps: int = 20,
    step_ms: int = 15,
    start: tuple[int, int] | None = None,
    absolute: bool = False,
) -> None:
    """按住右键拖动 (dx, dy) 像素——剑三的转向方式。

    dx>0 往右转、dx<0 往左转；dy 调整俯仰（可选，游戏默认上下控制俯仰）。
    先移到 ``start``（默认屏幕中心）按下右键，分 steps 步移动，再松开。
    ``absolute=False`` 用相对移动（raw input），``True`` 用绝对坐标移动（光标路径）。
    注意：结束时不还原光标——若游戏按光标位移转向，还原会把镜头转回去。
    """
    steps = max(1, int(steps))
    if start is None:
        vx, vy, vw, vh = virtual_screen()
        start = (vx + vw // 2, vy + vh // 2)
    mouse_move(int(start[0]), int(start[1]), settle_ms=60)
    _send(_absolute_mouse_input(int(start[0]), int(start[1]), MOUSEEVENTF_RIGHTDOWN))
    time.sleep(0.03)

    acc_x = 0.0
    acc_y = 0.0
    for i in range(steps):
        target_x = dx * (i + 1) / steps
        target_y = dy * (i + 1) / steps
        if absolute:
            mouse_move(int(start[0] + target_x), int(start[1] + target_y))
        else:
            mx = int(round(target_x - acc_x))
            my = int(round(target_y - acc_y))
            if mx or my:
                _send(_relative_mouse_input(mx, my))
            acc_x += mx
            acc_y += my
        time.sleep(max(0, int(step_ms)) / 1000.0)

    cur = cursor_position()
    _send(_absolute_mouse_input(cur[0], cur[1], MOUSEEVENTF_RIGHTUP))


def _key_input(vk: int, flags: int) -> INPUT:
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=0,
            wScan=scan,
            dwFlags=flags | KEYEVENTF_SCANCODE,
            time=0,
            dwExtraInfo=0,
        ),
    )


def key_down(vk: int) -> None:
    _send(_key_input(vk, 0))


def key_up(vk: int) -> None:
    _send(_key_input(vk, KEYEVENTF_KEYUP))


def key_press(vk: int, hold_ms: int = 40) -> None:
    key_down(vk)
    time.sleep(max(1, hold_ms) / 1000.0)
    key_up(vk)


KEY_NAMES = {
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "esc": 0x1B,
    "escape": 0x1B,
    "enter": 0x0D,
    "return": 0x0D,
    "space": 0x20,
    "tab": 0x09,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
}
KEY_NAMES.update({f"f{i}": 0x6F + i for i in range(1, 13)})


def parse_key(name: str) -> int:
    key = name.strip().lower()
    if key in KEY_NAMES:
        return KEY_NAMES[key]
    if len(key) == 1:
        char = key.upper()
        if char.isalpha() or char.isdigit():
            return ord(char)
        # Punctuation: use the keyboard layout.
        result = user32.VkKeyScanW(ord(key))
        vk = result & 0xFF
        if vk == 0xFF or vk == 0:
            raise ValueError(f"unsupported key: {name!r}")
        return vk
    raise ValueError(f"unsupported key: {name!r}")


def post_key(hwnd: int, vk: int, hold_ms: int = 40) -> None:
    """把按键直接投递到窗口消息队列（备用方案）。

    有些游戏不认 SendInput 的键盘注入（低频轮询或过滤 injected 事件），但仍会
    处理窗口消息；先按住修饰键（让 GetKeyState 为真），再 PostMessage 主键。
    """
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    lparam_down = 1 | (scan << 16)
    lparam_up = 0xC0000001 | (scan << 16)
    user32.PostMessageW(hwnd, 0x0100, vk, lparam_down)  # WM_KEYDOWN
    time.sleep(max(1, hold_ms) / 1000.0)
    user32.PostMessageW(hwnd, 0x0101, vk, lparam_up)  # WM_KEYUP


def post_hotkey(hwnd: int, combo: str, hold_ms: int = 60) -> None:
    """修饰键用 SendInput 按住，主键 PostMessage 给窗口。"""
    parts = [part for part in combo.replace(" ", "").split("+") if part]
    if not parts:
        raise ValueError("empty hotkey")
    vks = [parse_key(part) for part in parts]
    modifiers, main = vks[:-1], vks[-1]
    held: list[int] = []
    try:
        for vk in modifiers:
            key_down(vk)
            held.append(vk)
            time.sleep(0.05)
        post_key(hwnd, main, hold_ms=hold_ms)
    finally:
        for vk in reversed(held):
            key_up(vk)
            time.sleep(0.02)


def hotkey(combo: str, hold_ms: int = 40, gap_ms: int = 0) -> None:
    """Press e.g. 'ctrl+u' or 'alt+f1'.

    ``hold_ms`` is how long the final key stays down; ``gap_ms`` is the pause
    between modifier transitions. Games that poll the keyboard per frame need
    a longer hold (60-150ms) than the OS default.
    """
    parts = [part for part in combo.replace(" ", "").split("+") if part]
    if not parts:
        raise ValueError("empty hotkey")
    vks = [parse_key(part) for part in parts]
    gap = max(0, gap_ms) / 1000.0
    pressed: list[int] = []
    try:
        for vk in vks:
            key_down(vk)
            pressed.append(vk)
            time.sleep(gap if gap else 0.02)
        time.sleep(max(1, hold_ms) / 1000.0)
    finally:
        for vk in reversed(pressed):
            key_up(vk)
            time.sleep(gap if gap else 0.01)


def char_codes(text: str) -> list[int]:
    """每个字符对应的 WM_CHAR wParam（直接是字符码，与大小写无关的按键码区分开）。"""
    return [ord(ch) for ch in text]


def post_char(hwnd: int, ch: str, delay_ms: int = 60) -> None:
    """把单个字符作为 WM_CHAR 投递给窗口（绕过被过滤的 SendInput 键盘）。"""
    user32.PostMessageW(hwnd, WM_CHAR, ord(ch), 1)
    if delay_ms > 0:
        time.sleep(delay_ms / 1000.0)


def post_text(hwnd: int, text: str, delay_ms: int = 60) -> None:
    """逐字符投递整段文本。"""
    for ch in text:
        post_char(hwnd, ch, delay_ms=delay_ms)


def post_backspace(hwnd: int, count: int, delay_ms: int = 40) -> None:
    """连续发退格键（实测 WM_KEYDOWN + VK_BACK 有效）。"""
    for _ in range(max(0, count)):
        user32.PostMessageW(hwnd, WM_KEYDOWN, VK_BACK, 1)
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
