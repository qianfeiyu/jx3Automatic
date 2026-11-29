"""Elevated probe used to validate the scheduled-task channel.

No clicks: only records whether the task runs elevated, whether it can find
the game window, and saves one screenshot.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["JX3_CAPTURE_METHOD"] = "screen"

from jx3auto.core.capture import grab_window, save_image  # noqa: E402
from jx3auto.core.elevated import is_admin  # noqa: E402
from jx3auto.core.window import ensure_foreground, find_window  # noqa: E402

RESULT = ROOT / "debug" / "probe_result.json"


def main() -> int:
    result = {"ok": False, "admin": is_admin(), "ts": time.time()}
    try:
        info = find_window(title_contains=["剑网3"])
        result["window"] = info.describe()
        result["focused"] = bool(ensure_foreground(info.hwnd))
        time.sleep(0.5)
        frame = grab_window(info)
        out = ROOT / "debug" / "probe_game.png"
        save_image(out, frame)
        result["screenshot"] = str(out)
        result["size"] = list(frame.shape)
        result["ok"] = True
    except Exception as error:  # noqa: BLE001
        result["error"] = f"{type(error).__name__}: {error}"
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
