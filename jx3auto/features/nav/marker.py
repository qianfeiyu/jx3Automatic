"""路引标记（任务指引）识别与对准。"""

from __future__ import annotations

import cv2
import numpy as np

SCALES = (0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.15, 1.3, 1.5)


def find_marker(frame: np.ndarray, template: np.ndarray, threshold: float = 0.70):
    """多尺度找路引菱形标记，返回 (cx, cy, score, scale) 或 None。"""
    best = None
    for s in SCALES:
        tpl = template if abs(s - 1.0) < 1e-6 else cv2.resize(
            template, None, fx=s, fy=s, interpolation=cv2.INTER_LINEAR
        )
        if tpl.shape[0] >= frame.shape[0] or tpl.shape[1] >= frame.shape[1]:
            continue
        res = cv2.matchTemplate(frame, tpl, cv2.TM_CCOEFF_NORMED)
        _, maxv, _, maxloc = cv2.minMaxLoc(res)
        if maxv >= threshold and (best is None or maxv > best[2]):
            th, tw = tpl.shape[:2]
            best = (maxloc[0] + tw / 2.0, maxloc[1] + th / 2.0, float(maxv), s)
    return best


def face_marker(
    info,
    mouse,
    template: np.ndarray,
    *,
    tol_px: int = 45,
    px_per_deg: float = 11.1,
    screen_px_per_deg: float = 28.4,
    max_steps: int = 8,
    log=print,
) -> bool:
    """右键微调朝向，让路引标记水平居中（角色正对标记）。"""
    from jx3auto.core.capture import grab_window

    k = px_per_deg / screen_px_per_deg
    for i in range(max_steps):
        frame = grab_window(info)
        found = find_marker(frame, template)
        if found is None:
            log(f"{i}: 没找到路引标记")
            return False
        cx, cy, score, scale = found
        dx = cx - frame.shape[1] / 2.0
        log(f"{i}: 标记 x={cx:.0f} 偏移={dx:.0f}px score={score:.2f}")
        if abs(dx) <= tol_px:
            log("朝向已对准路引")
            return True
        drag = max(-600, min(600, int(dx * k)))
        mouse.right_drag(dx=drag, steps=20, step_ms=20)
        import time

        time.sleep(0.5)
    return False
