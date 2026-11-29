"""Per-monitor DPI awareness.

Must run before any Win32 window/coordinate call, otherwise Windows returns
virtualized (blurry) coordinates on scaled displays and click positions drift.
"""

from __future__ import annotations

import ctypes


def enable_dpi_awareness() -> str:
    """Best-effort per-monitor-v2 awareness. Returns which API succeeded."""
    user32 = ctypes.windll.user32
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except Exception:
        pass
    try:
        # PROCESS_PER_MONITOR_DPI_AWARE == 2
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
        return "system"
    except Exception:
        return "none"


AWARENESS = enable_dpi_awareness()
