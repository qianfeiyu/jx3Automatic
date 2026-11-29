"""Quick check: can we create an Interception context (elevated)? Prints to stdout."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.core.interception_mouse import InterceptionMouse  # noqa: E402


def main() -> int:
    try:
        with InterceptionMouse():
            print("CONTEXT_OK")
            return 0
    except Exception as error:  # noqa: BLE001
        print(f"CONTEXT_FAIL: {type(error).__name__}: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
