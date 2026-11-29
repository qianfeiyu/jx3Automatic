"""Client-area screen capture and debug image helpers."""

from __future__ import annotations

import ctypes
import os
from pathlib import Path

import cv2
import mss
import numpy as np
import win32gui
import win32ui

from .window import WindowInfo, physical_client_rect

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002


def _print_window(hwnd: int, width: int, height: int) -> np.ndarray | None:
    """Render the window client area into a bitmap.

    Works for GDI windows even when they are occluded. DirectX games may
    return a black frame; the caller falls back to a screen grab.
    """
    if win32gui.IsIconic(hwnd):
        return None
    hdc = win32gui.GetWindowDC(hwnd)
    if not hdc:
        return None
    source_dc = win32ui.CreateDCFromHandle(hdc)
    memory_dc = source_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    try:
        bitmap.CreateCompatibleBitmap(source_dc, width, height)
        memory_dc.SelectObject(bitmap)
        ok = ctypes.windll.user32.PrintWindow(
            hwnd, memory_dc.GetSafeHdc(), PW_CLIENTONLY | PW_RENDERFULLCONTENT
        )
        if not ok:
            return None
        info = bitmap.GetInfo()
        bits = bitmap.GetBitmapBits(True)
        frame = np.frombuffer(bits, dtype=np.uint8).reshape((info["bmHeight"], info["bmWidth"], 4))
        return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)
    except Exception:
        return None
    finally:
        try:
            win32gui.DeleteObject(bitmap.GetHandle())
        except Exception:
            pass
        memory_dc.DeleteDC()
        source_dc.DeleteDC()
        win32gui.ReleaseDC(hwnd, hdc)



_SCT = None


def _screen_handle():
    """复用同一个 mss 实例：每次新建要重新拿设备上下文，一次就要 90ms。"""
    global _SCT
    if _SCT is None:
        _SCT = mss.mss()
    return _SCT


def grab_rect(left: int, top: int, width: int, height: int) -> np.ndarray:
    """Capture a screen rectangle as BGR. Coordinates are physical pixels."""
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid capture size {width}x{height}")
    monitor = {"left": int(left), "top": int(top), "width": int(width), "height": int(height)}
    shot = _screen_handle().grab(monitor)
    frame = np.asarray(shot)
    if frame.size == 0:
        raise RuntimeError("capture returned an empty frame")
    if frame.ndim != 3 or frame.shape[2] != 4:
        raise RuntimeError(f"unexpected capture shape {frame.shape}")
    return cv2.cvtColor(frame, cv2.COLOR_BGRA2BGR)


def grab_window(info: WindowInfo) -> np.ndarray:
    """Capture the client area.

    ``JX3_CAPTURE_METHOD`` selects the backend:
      auto   (default) PrintWindow when it returns content, else screen grab
      window           PrintWindow only
      screen           desktop grab only (requires the window to be visible)
    """
    method = (os.environ.get("JX3_CAPTURE_METHOD") or "auto").strip().lower()
    left, top, width, height = physical_client_rect(info)
    if method == "screen":
        return grab_rect(left, top, width, height)

    frame = _print_window(info.hwnd, width, height)
    if method == "window":
        if frame is None or frame.size == 0:
            raise RuntimeError("PrintWindow failed; try JX3_CAPTURE_METHOD=screen")
        return frame

    if frame is not None and frame.size > 0:
        mean = float(frame.mean())
        std = float(frame.std())
        # A uniform near-black or near-white frame usually means the game did
        # not render through PrintWindow (common for DirectX surfaces).
        if not ((mean < 0.5) or (mean > 250.0 and std < 1.0)):
            return frame
    return grab_rect(left, top, width, height)


def save_image(path: str | Path, image: np.ndarray) -> Path:
    """cv2.imwrite with Unicode-path support."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    ok, encoded = cv2.imencode(target.suffix or ".png", image)
    if not ok:
        raise RuntimeError(f"failed to encode image for {target}")
    encoded.tofile(str(target))
    return target


def load_image(path: str | Path) -> np.ndarray:
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(target)
    data = np.fromfile(str(target), dtype=np.uint8)
    image = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if image is None:
        raise RuntimeError(f"failed to decode image {target}")
    return image


def draw_grid(image: np.ndarray, step: int = 100) -> np.ndarray:
    """Draw a labeled coordinate grid for reading crop boxes by eye."""
    out = image.copy()
    height, width = out.shape[:2]
    line_color = (70, 70, 70)
    text_color = (200, 200, 200)
    for x in range(0, width, step):
        cv2.line(out, (x, 0), (x, height), line_color, 1)
        cv2.putText(out, str(x), (x + 3, 16), cv2.FONT_HERSHEY_SIMPLEX, 0.4, text_color, 1, cv2.LINE_AA)
    for y in range(0, height, step):
        cv2.line(out, (0, y), (width, y), line_color, 1)
        cv2.putText(out, str(y), (3, y + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.4, text_color, 1, cv2.LINE_AA)
    return out
