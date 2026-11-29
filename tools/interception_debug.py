"""Debug: load interception.dll, create context, print pointer values (elevated)."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

DLL = Path(r"F:\work\jx3Automatic\tools\interception\Interception\library\x64\interception.dll")


def main() -> int:
    dll = ctypes.WinDLL(str(DLL))
    dll.interception_create_context.restype = ctypes.c_void_p
    ctx = dll.interception_create_context()
    print("create_context ->", ctx)
    if ctx:
        try:
            dll.interception_set_filter(ctx, 0, 12)  # filter=0, device=12
            print("set_filter OK")
        except Exception as error:  # noqa: BLE001
            print("set_filter FAIL:", error)
        try:
            dll.interception_destroy_context(ctx)
            print("destroy OK")
        except Exception as error:  # noqa: BLE001
            print("destroy FAIL:", error)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
