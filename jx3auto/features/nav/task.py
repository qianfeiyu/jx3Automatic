"""按目标标签导航：右键对准 → 走直线 → 出现 F 提示后交互。

起点（神行千里落点）和终点（活动任务板）都是固定的，所以路线可以试出来；
本模块提供可复用的闭环：

1. ``align_to_label``：右键小步转，掩码匹配目标标签（绿字），直到标签水平居中；
2. ``walk_until_prompt``：按 W 直线前进，每步检查 F 提示条，出现就停；
3. ``interact``：按 F 交互。

模板：
- templates/nav/label_huodong.png + label_huodong_mask.png（绿字「活动任务」，掩码只比绿字）
- templates/nav/prompt_huodong.png（金色「活动任务（F）」提示条）
"""

from __future__ import annotations

import time

import cv2
import numpy as np

from jx3auto.core.capture import grab_window
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import WindowInfo

# 右键拖动 1° 需要的像素（游戏里会打折扣，实测 900px 约 70~90°）
PX_PER_DEG = 13.0


def _masked_match(frame: np.ndarray, template: np.ndarray, mask: np.ndarray, threshold: float):
    """掩码模板匹配，返回 (center_x, center_y, score) 或 None。"""
    if frame is None or template is None or mask is None:
        return None
    res = cv2.matchTemplate(frame, template, cv2.TM_CCORR_NORMED, mask=mask)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    if maxv < threshold:
        return None
    th, tw = template.shape[:2]
    return (maxloc[0] + tw / 2.0, maxloc[1] + th / 2.0, float(maxv))


def _plain_match(frame: np.ndarray, template: np.ndarray, threshold: float):
    res = cv2.matchTemplate(frame, template, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    if maxv < threshold:
        return None
    th, tw = template.shape[:2]
    return (maxloc[0] + tw / 2.0, maxloc[1] + th / 2.0, float(maxv))


PROMPT_SCALES = (0.6, 0.75, 0.9, 1.0, 1.15, 1.35, 1.6)


def _multi_scale_match(frame: np.ndarray, template: np.ndarray, threshold: float):
    """F 提示条会随距离缩放，多尺度匹配。"""
    best = None
    for scale in PROMPT_SCALES:
        if abs(scale - 1.0) < 1e-6:
            tpl = template
        else:
            tpl = cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_LINEAR)
        found = _plain_match(frame, tpl, threshold)
        if found is not None and (best is None or found[2] > best[2]):
            best = (found[0], found[1], found[2], scale)
    return best


def load_templates(label: str = "label_huodong", prompt: str = "prompt_huodong"):
    from jx3auto.core.run import project_root

    base = project_root() / "templates" / "nav"
    tpl = cv2.imread(str(base / f"{label}.png"))
    mask = cv2.imread(str(base / f"{label}_mask.png"), cv2.IMREAD_GRAYSCALE)
    prompt_tpl = cv2.imread(str(base / f"{prompt}.png"))
    return tpl, mask, prompt_tpl


def align_to_label(
    info: WindowInfo,
    mouse: InterceptionMouse,
    template: np.ndarray,
    mask: np.ndarray,
    *,
    kb: Ps2Keyboard | None = None,
    log=print,
    step_deg: float = 8.0,
    max_steps: int = 40,
    tol_px: int = 70,
    px_per_deg: float = PX_PER_DEG,
) -> bool:
    """右键小步转，直到标签水平居中。返回是否对准。"""
    center_x = None
    last_dx = None
    stuck = 0
    for i in range(max_steps):
        frame = grab_window(info)
        if center_x is None:
            center_x = frame.shape[1] / 2.0
        found = _masked_match(frame, template, mask, 0.97)
        if found is not None:
            dx = found[0] - center_x
            log(f"对准：看到标签 score={found[2]:.2f}，水平偏移 {dx:.0f}px")
            if abs(dx) <= tol_px:
                log("对准完成")
                return True
            if last_dx is not None and abs(dx - last_dx) < 40:
                stuck += 1
            else:
                stuck = 0
            last_dx = dx
            if stuck >= 2 and kb is not None:
                log("对准卡住（相机可能贴墙），先退一步")
                kb.hold("s", 400)
                time.sleep(0.3)
                stuck = 0
                continue
            chunk = max(-150, min(150, int(dx)))
            mouse.right_drag(dx=chunk, steps=15)
            time.sleep(0.35)
            continue
        log(f"对准：第 {i + 1} 步没看到标签，右转 {step_deg}°")
        mouse.right_drag(dx=int(step_deg * px_per_deg), steps=8)
        time.sleep(0.35)
    return False


def walk_until_prompt(
    info: WindowInfo,
    kb: Ps2Keyboard,
    prompt_tpl: np.ndarray,
    *,
    label_tpl: np.ndarray | None = None,
    label_mask: np.ndarray | None = None,
    log=print,
    step_ms: int = 300,
    max_steps: int = 12,
    threshold: float = 0.85,
) -> bool:
    """按 W 小步前进，每步检查 F 提示条（多尺度）；提示出现就停。"""
    for i in range(max_steps):
        frame = grab_window(info)
        found = _multi_scale_match(frame, prompt_tpl, threshold)
        if found is not None:
            log(f"看到 F 提示（第 {i} 步）score={found[2]:.2f} scale={found[3]:.2f}")
            return True
        if label_tpl is not None and label_mask is not None:
            label = _masked_match(frame, label_tpl, label_mask, 0.97)
            log(f"第 {i} 步：标签 {'在' if label else '不在'}，提示未出现")
            if label is None and i >= 2:
                log("标签已经看不到，先停下")
                return False
        kb.hold("w", step_ms)
        time.sleep(0.2)
    frame = grab_window(info)
    return _multi_scale_match(frame, prompt_tpl, threshold) is not None


def interact(kb: Ps2Keyboard, key: str = "f", hold_ms: int = 120) -> None:
    kb.press(key, hold_ms=hold_ms)


def goto_target(
    info: WindowInfo,
    mouse: InterceptionMouse,
    kb: Ps2Keyboard,
    *,
    arrived_m: float = 3.0,
    ratio: float = 11.1,
    clamp: int = 500,
    max_steps: int = 90,
    walk_ms: int = 450,
    log=print,
) -> bool:
    """对准并走向当前选中的焦点目标，距离 < arrived_m 时按 F。

    依赖：焦点列表里已选中目标（底部有距离+箭头）。
    """
    from jx3auto.features.nav.bearing import find_bearing_arrow
    from jx3auto.features.nav.distance import read_distance

    stuck = 0
    last_ang = None
    for i in range(max_steps):
        frame = grab_window(info)
        dist = read_distance(frame)
        arrow = find_bearing_arrow(frame)
        ang = None if arrow is None else arrow[0]
        log(f"第 {i} 步：距离={dist} 角度={None if ang is None else round(ang)}")
        if dist is not None and dist < arrived_m:
            log("到达目标附近，按 F")
            interact(kb)
            return True
        if ang is not None and abs(ang) > 15:
            if last_ang is not None and abs(ang - last_ang) < 3:
                stuck += 1
            else:
                stuck = 0
            last_ang = ang
            if stuck >= 2:
                log("拖动没生效（可能贴墙），先往前走一步")
                kb.hold("w", walk_ms)
                time.sleep(0.4)
                stuck = 0
                continue
            drag = max(-clamp, min(clamp, int(ang * ratio)))
            for _attempt in range(3):
                mouse.right_drag(dx=drag, steps=25, step_ms=20)
                time.sleep(0.6)
                again = find_bearing_arrow(grab_window(info))
                if again is not None and abs(((again[0] - ang) + 540) % 360 - 180) > 3:
                    break
            continue
        kb.hold("w", walk_ms)
        time.sleep(0.3)
    log("步数用完还没到")
    return False


def _ocr(frame, box):
    from jx3auto.features.nav.distance import _engine

    x, y, w, h = box
    crop = frame[y : y + h, x : x + w]
    result, _ = _engine()(crop)
    out = []
    for b, text, score in (result or []):
        xs = [p[0] for p in b]
        ys = [p[1] for p in b]
        out.append((min(xs) + x, min(ys) + y, str(text), float(score)))
    return out


def select_focus_target(
    info: WindowInfo,
    mouse: InterceptionMouse,
    name: str = "活动任务",
    *,
    list_box: tuple[int, int, int, int] = (2020, 850, 200, 550),
    cursor_xy: tuple[int, int] = (2050, 900),
    max_scrolls: int = 8,
    log=print,
) -> bool:
    """在焦点列表里滚动查找并选中目标（默认「活动任务」）。"""
    import ctypes

    frame_h = grab_window(info).shape[0]
    frame = grab_window(info)
    left, top = 0, info.client_origin[1] if hasattr(info, "client_origin") else 29
    ctypes.windll.user32.SetCursorPos(int(cursor_xy[0]), int(cursor_xy[1] + top))
    time.sleep(0.3)
    for i in range(max_scrolls + 1):
        frame = grab_window(info)
        rows = _ocr(frame, list_box)
        for x, y, text, score in rows:
            if name in text:
                log(f"焦点列表里找到「{name}」（{text}，y={y}）")
                # 点击该行
                click_x = int(cursor_xy[0])
                click_y = int(y + 8)
                ctypes.windll.user32.SetCursorPos(click_x, click_y + top)
                time.sleep(0.15)
                from jx3auto.core.input import click

                click(click_x, click_y + top)
                time.sleep(0.8)
                return True
        if i == max_scrolls:
            break
        log(f"第 {i + 1} 次滚动焦点列表")
        mouse.wheel(rolling=-120, times=3)
        time.sleep(0.5)
    log(f"焦点列表里没找到「{name}」")
    return False
