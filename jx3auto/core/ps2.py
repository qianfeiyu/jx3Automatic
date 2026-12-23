"""PS/2 端口键盘注入（InpOut32），绕过剑三对 SendInput 的过滤。

原理：``inpoutx64.dll`` 自带签名驱动，允许用户态读写硬件端口。我们把扫描码
写进 8042 键盘控制器的输出缓冲（先向 0x64 发 0xD2，再把数据写给 0x60），
系统收到的是「真实硬件键盘」事件——和按键精灵的硬件模拟同级。

要求：

- 管理员权限（驱动首次加载时安装；之后每次打开也要能加载驱动）；
- 游戏窗口在前台，否则按键会落到别的窗口（调用方负责聚焦）。

用法::

    from jx3auto.core.ps2 import Ps2Keyboard

    kb = Ps2Keyboard()          # 非管理员会抛 Ps2Unavailable
    kb.press("m")               # 点按
    kb.hold("w", 1500)          # 按住 1.5 秒
    kb.double_tap("w")          # 双击 W（进大轻功）
    kb.press("space", modifiers=("shift",))   # Shift+Space
"""

from __future__ import annotations

import ctypes
import time
from pathlib import Path
from typing import Iterable

from .run import project_root

DEFAULT_DLL = project_root() / "tools" / "inpout" / "x64" / "inpoutx64.dll"

# PS/2 set-1 扫描码（make code）
SCANCODES: dict[str, int] = {
    # 字母
    "a": 0x1E, "b": 0x30, "c": 0x2E, "d": 0x20, "e": 0x12, "f": 0x21,
    "g": 0x22, "h": 0x23, "i": 0x17, "j": 0x24, "k": 0x25, "l": 0x26,
    "m": 0x32, "n": 0x31, "o": 0x18, "p": 0x19, "q": 0x10, "r": 0x13,
    "s": 0x1F, "t": 0x14, "u": 0x16, "v": 0x2F, "w": 0x11, "x": 0x2D,
    "y": 0x15, "z": 0x2C,
    # 主键盘数字
    "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05, "5": 0x06, "6": 0x07,
    "7": 0x08, "8": 0x09, "9": 0x0A, "0": 0x0B,
    # 控制键
    "esc": 0x01, "tab": 0x0F, "enter": 0x1C, "space": 0x39, "backspace": 0x0E,
    "f1": 0x3B, "f2": 0x3C, "f3": 0x3D, "f4": 0x3E, "f5": 0x3F, "f6": 0x40,
    "f7": 0x41, "f8": 0x42, "f9": 0x43, "f10": 0x44, "f11": 0x57, "f12": 0x58,
    # 修饰键
    "shift": 0x2A, "ctrl": 0x1D, "alt": 0x38,
    # 方向
    "up": 0x48, "down": 0x50, "left": 0x4B, "right": 0x4D,
    # 符号
    "-": 0x0C, "=": 0x0D, "[": 0x1A, "]": 0x1B, ";": 0x27, "'": 0x28,
    "`": 0x29, "\\": 0x2B, ",": 0x33, ".": 0x34, "/": 0x35,
}

# 需要 Shift 的符号（扫描码 + 按住 shift）
SHIFT_SYMBOLS: dict[str, str] = {
    "!": "1", "@": "2", "#": "3", "$": "4", "%": "5", "^": "6",
    "&": "7", "*": "8", "(": "9", ")": "0", "_": "-", "+": "=",
    "{": "[", "}": "]", ":": ";", '"': "'", "~": "`", "|": "\\",
    "<": ",", ">": ".", "?": "/",
}


class Ps2Unavailable(RuntimeError):
    """驱动没加载 / 不是管理员 / DLL 缺失。"""


def _sleep_precise(seconds: float) -> None:
    """精确等待：最后 10ms 自旋。

    Windows 上 time.sleep 的粒度约 15ms，而空中纠偏注入的按住时长只有 22~80ms
    （inject_hold 的结果）——被拉长 50% 以上就会转过头，偏离来回振荡、越纠越大
    （2026-12-07 实测：同一条 1120 尺航线纠偏后偏差从 19 尺涨到 123 尺）。
    """
    if seconds <= 0:
        return
    target = time.perf_counter() + seconds
    while True:
        left = target - time.perf_counter()
        if left <= 0:
            return
        if left > 0.010:
            time.sleep(left - 0.005)


class Ps2Keyboard:
    """PS/2 硬件键盘注入。"""

    def __init__(self, dll_path: str | Path | None = None, use_d2: bool = True) -> None:
        if dll_path:
            path = Path(dll_path)
            self.dll_path = path if path.is_absolute() else project_root() / path
        else:
            self.dll_path = DEFAULT_DLL
        self.use_d2 = use_d2
        self._lib = None

    # --- 生命周期 ---------------------------------------------------------
    def open(self) -> bool:
        """加载 DLL 并确认驱动可用；不可用时抛 Ps2Unavailable。"""
        if self._lib is not None:
            return True
        if not self.dll_path.is_file():
            raise Ps2Unavailable(f"InpOut32 DLL 不存在: {self.dll_path}")
        try:
            lib = ctypes.WinDLL(str(self.dll_path))
        except OSError as error:
            raise Ps2Unavailable(f"加载 {self.dll_path} 失败: {error}") from error
        lib.Inp32.argtypes = [ctypes.c_short]
        lib.Inp32.restype = ctypes.c_ubyte
        lib.Out32.argtypes = [ctypes.c_short, ctypes.c_short]
        lib.Out32.restype = None
        lib.IsInpOutDriverOpen.restype = ctypes.c_bool
        if not lib.IsInpOutDriverOpen():
            raise Ps2Unavailable("InpOut 驱动未打开：请以管理员身份运行")
        self._lib = lib
        return True

    def close(self) -> None:
        self._lib = None

    def __enter__(self) -> "Ps2Keyboard":
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- 底层 -------------------------------------------------------------
    def _wait_input_clear(self, timeout_s: float = 0.2) -> None:
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            if (self._lib.Inp32(0x64) & 0x02) == 0:
                return
            time.sleep(0.001)
        status = int(self._lib.Inp32(0x64))
        # 2026-12-23 实测偶发：等 0.2 秒 bit1 都不清，然后整个按键服务崩溃。
        # 先记下原始状态、把积压的输出缓冲读掉，再宽限一次；还不行才放弃。
        print(f"[ps2] 8042 输入缓冲忙（status=0x{status:02X}），清输出缓冲后重试", flush=True)
        if status & 0x01:
            try:
                self._lib.Inp32(0x60)
            except Exception:  # noqa: BLE001
                pass
        time.sleep(0.01)
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            if (self._lib.Inp32(0x64) & 0x02) == 0:
                return
            time.sleep(0.001)
        status = int(self._lib.Inp32(0x64))
        raise Ps2Unavailable(f"8042 输入缓冲一直忙（status=0x{status:02X}）")

    def _send_byte(self, byte: int) -> None:
        """把一个字节投进 8042 输出缓冲（0xD2 命令 + 0x60 数据）。"""
        self._wait_input_clear()
        if self.use_d2:
            self._lib.Out32(0x64, 0xD2)
            self._wait_input_clear()
        self._lib.Out32(0x60, byte & 0xFF)
        # 端口处理字节的间隔：本意是 2ms，但 time.sleep 实际会拖到 ~15ms，
        # 给每一次按键都平白加了 15ms——纠偏那种 22ms 的短按会被放大 68%。
        _sleep_precise(0.002)

    # --- 按键 -------------------------------------------------------------
    def key_down(self, key: str) -> None:
        self._send_byte(self._code(key))

    def key_up(self, key: str) -> None:
        self._send_byte(self._code(key) | 0x80)

    def press(
        self,
        key: str,
        hold_ms: int = 120,
        modifiers: Iterable[str] = (),
    ) -> None:
        """点按一个键，可带修饰键（shift/ctrl/alt）。"""
        mods = [self._code(m) for m in modifiers]
        for code in mods:
            self._send_byte(code)
        self._send_byte(self._code(key))
        _sleep_precise(max(1, hold_ms) / 1000.0)
        self._send_byte(self._code(key) | 0x80)
        for code in reversed(mods):
            self._send_byte(code | 0x80)

    def hold(self, key: str, ms: int) -> None:
        """按住一个键 ms 毫秒后松开。"""
        self._send_byte(self._code(key))
        _sleep_precise(max(1, ms) / 1000.0)
        self._send_byte(self._code(key) | 0x80)

    def double_tap(self, key: str, gap_ms: int = 90, hold_ms: int = 40) -> None:
        """双击（大轻功的「双击 W」）。"""
        self.press(key, hold_ms=hold_ms)
        _sleep_precise(gap_ms / 1000.0)
        self.press(key, hold_ms=hold_ms)

    def text(self, value: str, gap_ms: int = 30) -> None:
        """按字符依次敲（仅 ASCII 可见字符 + 空格/回车/退格）。"""
        for ch in value:
            if ch == "\n":
                self.press("enter", hold_ms=40)
            elif ch == "\b":
                self.press("backspace", hold_ms=40)
            elif ch == " ":
                self.press("space", hold_ms=40)
            elif ch in SHIFT_SYMBOLS:
                self.press(SHIFT_SYMBOLS[ch], hold_ms=40, modifiers=("shift",))
            elif ch.isupper():
                self.press(ch.lower(), hold_ms=40, modifiers=("shift",))
            else:
                self.press(ch, hold_ms=40)
            time.sleep(gap_ms / 1000.0)

    # --- 工具 -------------------------------------------------------------
    @staticmethod
    def _code(key: str) -> int:
        k = str(key).strip().lower()
        if k in SCANCODES:
            return SCANCODES[k]
        raise KeyError(f"未知按键 {key!r}（可用: {', '.join(sorted(SCANCODES))}）")


class Ps2Mouse:
    """PS/2 辅助端口鼠标注入（右键拖动转向）。

    用 0xD4 命令把后续字节路由给鼠标（辅助设备），3 字节标准包：
    flags（含左右键位、X/Y 符号）| dx | dy。
    """

    def __init__(self, dll_path: str | Path | None = None) -> None:
        if dll_path:
            path = Path(dll_path)
            self.dll_path = path if path.is_absolute() else project_root() / path
        else:
            self.dll_path = DEFAULT_DLL
        self._lib = None

    def open(self) -> bool:
        if self._lib is not None:
            return True
        if not self.dll_path.is_file():
            raise Ps2Unavailable(f"InpOut32 DLL 不存在: {self.dll_path}")
        try:
            lib = ctypes.WinDLL(str(self.dll_path))
        except OSError as error:
            raise Ps2Unavailable(f"加载 {self.dll_path} 失败: {error}") from error
        lib.Inp32.argtypes = [ctypes.c_short]
        lib.Inp32.restype = ctypes.c_ubyte
        lib.Out32.argtypes = [ctypes.c_short, ctypes.c_short]
        lib.Out32.restype = None
        lib.IsInpOutDriverOpen.restype = ctypes.c_bool
        if not lib.IsInpOutDriverOpen():
            raise Ps2Unavailable("InpOut 驱动未打开：请以管理员身份运行")
        self._lib = lib
        return True

    def close(self) -> None:
        self._lib = None

    def __enter__(self) -> "Ps2Mouse":
        self.open()
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _wait_input_clear(self, timeout_s: float = 0.2) -> None:
        deadline = time.perf_counter() + timeout_s
        while time.perf_counter() < deadline:
            if (self._lib.Inp32(0x64) & 0x02) == 0:
                return
            time.sleep(0.001)
        raise Ps2Unavailable("8042 输入缓冲一直忙")

    def _send_aux(self, byte: int) -> None:
        self._wait_input_clear()
        self._lib.Out32(0x64, 0xD4)
        self._wait_input_clear()
        self._lib.Out32(0x60, int(byte) & 0xFF)
        _sleep_precise(0.002)

    def move(self, dx: int = 0, dy: int = 0, buttons: int = 0) -> None:
        """发一个鼠标包：dx/dy ∈ -255..255；buttons 位 0/1/2 = 左/右/中键。"""
        flags = 0x08 | (int(buttons) & 0x07)
        if dx < 0:
            flags |= 0x10
        if dy < 0:
            flags |= 0x20
        self._send_aux(flags)
        self._send_aux(abs(int(dx)) & 0xFF)
        self._send_aux(abs(int(dy)) & 0xFF)

    def right_drag(self, dx: int, dy: int = 0, steps: int = 20, step_ms: int = 15) -> None:
        """按住右键拖动 (dx, dy)：剑三的转向。dx>0 右转、dx<0 左转。"""
        steps = max(1, int(steps))
        self.move(0, 0, buttons=0x02)
        acc_x = 0.0
        acc_y = 0.0
        for i in range(steps):
            target_x = dx * (i + 1) / steps
            target_y = dy * (i + 1) / steps
            mx = int(round(target_x - acc_x))
            my = int(round(target_y - acc_y))
            if mx or my:
                self.move(mx, my, buttons=0x02)
            acc_x += mx
            acc_y += my
            time.sleep(max(0, int(step_ms)) / 1000.0)
        self.move(0, 0, buttons=0x00)


def ps2_available(dll_path: str | Path | None = None) -> bool:
    """快速探测：管理员 + 驱动可用。"""
    try:
        with Ps2Keyboard(dll_path):
            return True
    except Ps2Unavailable:
        return False
