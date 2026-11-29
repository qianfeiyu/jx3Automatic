"""Test PS/2 port keyboard injection via InpOut32 (hardware-level, like 按键精灵 硬件模拟).

Run elevated (the DLL installs/loads its signed driver on first use).
Writes a key's make/break scancode directly to the 8042 controller ports
(0x64 status / 0x60 data) and screenshots the game before/after.
"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.core.capture import grab_window, save_image  # noqa: E402
from jx3auto.core.window import ensure_foreground, find_window  # noqa: E402

import win32gui  # noqa: E402

DLL = ROOT / "tools" / "inpout" / "x64" / "inpoutx64.dll"
OUT_DIR = ROOT / "debug" / "inpout"
RESULT = OUT_DIR / "result.json"

# PS/2 set-1 scancodes: make code, break = make | 0x80
KEYS = {"esc": 0x01, "w": 0x11, "m": 0x32, "space": 0x39, "f1": 0x3B}


def wait_input_clear(lib) -> bool:
    """Poll 0x64 until the input buffer is empty (bit1 clear)."""
    for _ in range(2000):
        if (lib.Inp32(0x64) & 0x02) == 0:
            return True
        time.sleep(0.001)
    return False


def send_byte(lib, byte: int, use_d2: bool = True) -> None:
    """Put one byte into the 8042 output buffer (D2) or straight to 0x60."""
    wait_input_clear(lib)
    if use_d2:
        lib.Out32(0x64, 0xD2)
        wait_input_clear(lib)
    lib.Out32(0x60, byte)
    time.sleep(0.002)


def send_scancode(lib, code: int, hold_ms: int = 120, use_d2: bool = True) -> None:
    send_byte(lib, code, use_d2)
    time.sleep(hold_ms / 1000.0)
    send_byte(lib, code | 0x80, use_d2)


def main(argv: list[str]) -> int:
    key = argv[1] if len(argv) > 1 else "m"
    code = KEYS.get(key.lower())
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    result: dict = {"ok": False, "key": key, "code": code}

    try:
        lib = ctypes.WinDLL(str(DLL))
        lib.Inp32.argtypes = [ctypes.c_short]
        lib.Inp32.restype = ctypes.c_ubyte
        lib.Out32.argtypes = [ctypes.c_short, ctypes.c_short]
        lib.Out32.restype = None
        lib.IsInpOutDriverOpen.restype = ctypes.c_bool
        result["driver_open"] = bool(lib.IsInpOutDriverOpen())
        result["status_64"] = int(lib.Inp32(0x64))
    except Exception as error:  # noqa: BLE001
        result["error"] = f"{type(error).__name__}: {error}"
        RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1

    if not result["driver_open"]:
        result["error"] = "InpOut driver not open (run elevated)"
        RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1

    try:
        info = find_window(title_contains=["剑网3"])
        result["window"] = info.describe()
        focused = False
        for _ in range(15):
            ensure_foreground(info.hwnd)
            time.sleep(0.2)
            if win32gui.GetForegroundWindow() == info.hwnd:
                focused = True
                break
        result["foreground"] = focused
        if not focused:
            result["error"] = "could not focus game window"
            RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            return 1
        time.sleep(0.5)
        before = grab_window(info)
        save_image(OUT_DIR / "before.png", before)

        if code is not None:
            send_scancode(lib, code, use_d2=(argv[2].lower() != "plain") if len(argv) > 2 else True)
            time.sleep(1.5)
            after = grab_window(info)
            save_image(OUT_DIR / "after.png", after)
            result["sent"] = True
        else:
            result["error"] = f"unknown key {key}"
            RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            return 1
        result["ok"] = True
    except Exception as error:  # noqa: BLE001
        result["error"] = f"{type(error).__name__}: {error}"

    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
