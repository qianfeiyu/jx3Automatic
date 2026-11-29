"""选角阶段：按配置的角色名找到右侧列表里那一行，点它，再点「进入游戏」。"""

from __future__ import annotations

import re
from typing import Any

import numpy as np

from jx3auto.core.session import GameSession
from jx3auto.core.vision import best_match

_ILLEGAL = re.compile(r'[\\/:*?"<>|]')


def character_template(cfg: dict[str, Any], name: str | None = None) -> str:
    """角色名 → 模板名 ``login/characters/<名字>``（非法字符换成下划线）。"""
    who = str(name or cfg.get("character", "")).strip()
    safe = _ILLEGAL.sub("_", who)
    return f"login/characters/{safe}"


def pick_character(
    session: GameSession,
    frame: np.ndarray,
    template: np.ndarray | None,
    threshold: float,
) -> bool:
    """命中角色行就点它；没命中返回 False，由调用方报错退出（绝不瞎点默认角色）。"""
    if template is None:
        return False
    match = best_match(frame, template, threshold)
    if match is None:
        return False
    session.click_match(match)
    return True


def enter_game(
    session: GameSession,
    cfg: dict[str, Any],
    template: np.ndarray | None = None,
    threshold: float = 0.85,
) -> bool:
    """点底部「进入游戏」：模板优先，坐标兜底。"""
    if template is not None:
        match = best_match(session.grab(), template, threshold)
        if match is not None:
            session.click_match(match)
            return True
    point = cfg.get("enter_game_button")
    if not point:
        return False
    session.click_client(int(point[0]), int(point[1]))
    return True


# --- OCR 兜底：新赛季选角界面模板经常对不上，用文字兜底 -------------------

_OCR = None


def _ocr():
    global _OCR
    if _OCR is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR = RapidOCR()
    return _OCR


def enter_game_visible(frame: np.ndarray) -> bool:
    """底部有没有「进入游戏」字样（选角页的标志）。"""
    h, w = frame.shape[:2]
    crop = frame[int(h * 0.88) : h, int(w * 0.30) : int(w * 0.70)]
    result, _ = _ocr()(crop)
    for _box, text, _score in result or []:
        if "进入游戏" in str(text):
            return True
    return False


def find_character_row(frame: np.ndarray, name: str) -> tuple[int, int] | None:
    """在右侧角色列表里 OCR 找角色名，返回行中心（客户区坐标）。"""
    if not name:
        return None
    h, w = frame.shape[:2]
    x0, y0 = int(w * 0.70), int(h * 0.10)
    crop = frame[y0 : int(h * 0.55), x0:w]
    result, _ = _ocr()(crop)
    for box, text, _score in result or []:
        if name in str(text):
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            return int(sum(xs) / len(xs)) + x0, int(sum(ys) / len(ys)) + y0
    return None
