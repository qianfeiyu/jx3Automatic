"""Elevation helpers.

The game runs at high integrity, so a normal process cannot inject clicks.
Production runs go through the Windows scheduled tasks registered by
``tools/setup_tasks.ps1``; this module only reports whether the current
process is elevated (used to fail early with a clear message).
"""

from __future__ import annotations

import ctypes


def is_admin() -> bool:
    """True when the current process runs elevated (can click the game)."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
