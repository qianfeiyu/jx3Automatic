"""Record a real 大轻功 flight: raw key transitions + mouse samples.

Run it from a normal (non-elevated) shell; GetAsyncKeyState reads the global
physical key state even when the game window has focus. The user flies once,
then the JSON timeline is turned into a fixed 按键精灵 replay script.

Usage:
    python tools/record_flight.py [duration_s] [countdown_s]
"""

from __future__ import annotations

import ctypes
import json
import sys
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

user32 = ctypes.windll.user32
OUT_DIR = Path(r"F:\work\jx3Automatic\debug")

KEYS = {
    "W": 0x57,
    "A": 0x41,
    "S": 0x53,
    "D": 0x44,
    "SPACE": 0x20,
    "SHIFT": 0x10,
    "Q": 0x51,
    "E": 0x45,
    "R": 0x52,
}
BUTTONS = {"L": 0x01, "R": 0x02, "M": 0x04}


def main() -> int:
    duration = float(sys.argv[1]) if len(sys.argv) > 1 else 25.0
    countdown = float(sys.argv[2]) if len(sys.argv) > 2 else 5.0

    print(f"倒计时 {countdown:.0f}s …", flush=True)
    end = time.perf_counter() + countdown
    while time.perf_counter() < end:
        time.sleep(0.05)

    state = {name: False for name in KEYS}
    buttons = {name: False for name in BUTTONS}
    events: list[dict] = []
    mouse: list[list] = []
    stop_file = OUT_DIR / "stop_record"
    stop_file.unlink(missing_ok=True)
    start = time.perf_counter()
    print("RECORDING", flush=True)

    next_mouse = 0.0
    while True:
        t = time.perf_counter() - start
        if t > duration or stop_file.exists():
            break
        for name, vk in KEYS.items():
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            if down != state[name]:
                state[name] = down
                events.append({"t": round(t, 3), "key": name, "down": down})
        for name, vk in BUTTONS.items():
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            if down != buttons[name]:
                buttons[name] = down
                events.append({"t": round(t, 3), "button": name, "down": down})
        if t >= next_mouse:
            point = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            mouse.append([round(t, 3), int(point.x), int(point.y)])
            next_mouse = t + 0.02
        time.sleep(0.003)

    out = OUT_DIR / f"flight_{datetime.now():%Y%m%d_%H%M%S}.json"
    payload = {
        "duration": duration,
        "events": events,
        "mouse": mouse,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    print(f"SAVED {out}", flush=True)
    print(f"events={len(events)} mouse_samples={len(mouse)}", flush=True)
    for item in events:
        print(item, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
