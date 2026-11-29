"""Elevated input probe: does the game accept injected keyboard/mouse?

Reads a JSON job, focuses the game window, executes the ops (key presses,
holds, waits, screenshots) and writes ``debug/keytest/result.json`` plus the
screenshots. Run it through a scheduled task so the injection happens at high
integrity, the same context the real features use.

Ops::

    {"op": "shot", "name": "before"}
    {"op": "wait", "ms": 200}
    {"op": "key", "key": "space", "hold_ms": 60}      # SendInput scancode
    {"op": "key_vk", "key": "space"}                  # SendInput virtual key
    {"op": "key_mixed", "key": "space"}               # vk + scan + scancode
    {"op": "key_legacy", "key": "space"}              # keybd_event
    {"op": "post_key", "key": "m"}                    # PostMessage WM_KEYDOWN/UP
    {"op": "post_hold", "key": "w", "ms": 1200}       # PostMessage key down, wait, up
    {"op": "move", "x": 2140, "y": 1330}              # screen coords
    {"op": "click", "x": 100, "y": 100}               # screen coords
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["JX3_CAPTURE_METHOD"] = "screen"

from jx3auto.core import input as keys  # noqa: E402
from jx3auto.core.capture import grab_window, save_image  # noqa: E402
from jx3auto.core.elevated import is_admin  # noqa: E402
from jx3auto.core.window import ensure_foreground, find_window  # noqa: E402

user32 = ctypes.windll.user32
DEFAULT_JOB = ROOT / "debug" / "keytest_job.json"
SHOT_DIR = ROOT / "debug" / "keytest"
RESULT = SHOT_DIR / "result.json"

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101


def _send_vk(vk: int, up: bool) -> None:
    keys._send(
        keys.INPUT(
            type=keys.INPUT_KEYBOARD,
            ki=keys.KEYBDINPUT(
                wVk=vk,
                wScan=0,
                dwFlags=keys.KEYEVENTF_KEYUP if up else 0,
                time=0,
                dwExtraInfo=0,
            ),
        )
    )


def _send_mixed(vk: int, up: bool) -> None:
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    keys._send(
        keys.INPUT(
            type=keys.INPUT_KEYBOARD,
            ki=keys.KEYBDINPUT(
                wVk=vk,
                wScan=scan,
                dwFlags=(keys.KEYEVENTF_SCANCODE | keys.KEYEVENTF_KEYUP) if up else keys.KEYEVENTF_SCANCODE,
                time=0,
                dwExtraInfo=0,
            ),
        )
    )


def _post_key(hwnd: int, vk: int, hold_ms: int) -> None:
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    user32.PostMessageW(hwnd, WM_KEYDOWN, vk, 1 | (scan << 16))
    time.sleep(max(1, hold_ms) / 1000.0)
    user32.PostMessageW(hwnd, WM_KEYUP, vk, 0xC0000001 | (scan << 16))


def _legacy(vk: int, hold_ms: int) -> None:
    scan = user32.MapVirtualKeyW(vk, 0) & 0xFF
    user32.keybd_event(vk, scan, 0, 0)
    time.sleep(max(1, hold_ms) / 1000.0)
    user32.keybd_event(vk, scan, 2, 0)


def _shot(info, name: str, shots: list[dict]) -> None:
    frame = grab_window(info)
    path = SHOT_DIR / f"{name}.png"
    save_image(path, frame)
    shots.append({"name": name, "path": str(path), "mean": round(float(frame.mean()), 2)})


def main(argv: list[str]) -> int:
    job_path = Path(argv[1]) if len(argv) > 1 else DEFAULT_JOB
    job = json.loads(job_path.read_text(encoding="utf-8-sig"))
    result: dict = {"ok": False, "admin": is_admin(), "ts": time.time(), "shots": []}
    try:
        info = find_window(title_contains=job.get("title_contains", ["剑网3"]))
        result["window"] = info.describe()
        result["focused"] = bool(ensure_foreground(info.hwnd))
        time.sleep(float(job.get("settle_ms", 600)) / 1000.0)
        SHOT_DIR.mkdir(parents=True, exist_ok=True)

        for op in job.get("ops", []):
            kind = op.get("op")
            if kind == "shot":
                name = str(op.get("name") or f"shot{len(result['shots'])}")
                _shot(info, name, result["shots"])
            elif kind == "wait":
                time.sleep(float(op.get("ms", 0)) / 1000.0)
            elif kind == "key":
                keys.key_press(keys.parse_key(str(op["key"])), hold_ms=int(op.get("hold_ms", 50)))
            elif kind == "key_vk":
                vk = keys.parse_key(str(op["key"]))
                _send_vk(vk, False)
                time.sleep(int(op.get("hold_ms", 50)) / 1000.0)
                _send_vk(vk, True)
            elif kind == "key_mixed":
                vk = keys.parse_key(str(op["key"]))
                _send_mixed(vk, False)
                time.sleep(int(op.get("hold_ms", 50)) / 1000.0)
                _send_mixed(vk, True)
            elif kind == "key_legacy":
                _legacy(keys.parse_key(str(op["key"])), int(op.get("hold_ms", 50)))
            elif kind == "post_key":
                _post_key(info.hwnd, keys.parse_key(str(op["key"])), int(op.get("hold_ms", 60)))
            elif kind == "post_hold":
                _post_key(info.hwnd, keys.parse_key(str(op["key"])), int(op.get("ms", 800)))
            elif kind == "move":
                keys.mouse_move(int(op["x"]), int(op["y"]))
            elif kind in {"mdown", "mup"}:
                x, y = int(op["x"]), int(op["y"])
                left = op.get("button", "left") == "left"
                if kind == "mdown":
                    flag = keys.MOUSEEVENTF_LEFTDOWN if left else keys.MOUSEEVENTF_RIGHTDOWN
                else:
                    flag = keys.MOUSEEVENTF_LEFTUP if left else keys.MOUSEEVENTF_RIGHTUP
                keys._send(keys._absolute_mouse_input(x, y, flag))
            elif kind == "click":
                keys.click(int(op["x"]), int(op["y"]), hold_ms=int(op.get("hold_ms", 60)))
            elif kind == "wheel":
                x, y = int(op.get("x", 0)), int(op.get("y", 0))
                if x or y:
                    keys.mouse_move(x, y)
                    time.sleep(0.2)
                delta = int(op.get("delta", -120))
                for _ in range(max(1, int(op.get("times", 1)))):
                    user32.mouse_event(0x0800, 0, 0, delta, 0)
                    time.sleep(0.06)
            elif kind == "post_text":
                keys.post_text(info.hwnd, str(op.get("text", "")), delay_ms=int(op.get("delay_ms", 60)))
            else:
                raise ValueError(f"unknown op {kind!r}")
        result["ok"] = True
    except Exception as error:  # noqa: BLE001
        result["error"] = f"{type(error).__name__}: {error}"
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
