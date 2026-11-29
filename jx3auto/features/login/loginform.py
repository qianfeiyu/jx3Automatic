"""登录表单阶段：点密码框、清空、投递密码、按圆点数量校验、点登录。"""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from jx3auto.core.input import post_backspace, post_text
from jx3auto.core.session import GameSession
from jx3auto.core.vision import best_match, count_dots


def password_ok(frame: np.ndarray, cfg: dict[str, Any], want: int) -> bool:
    """密码框里是不是正好 ``want`` 个圆点。"""
    box = tuple(int(v) for v in cfg.get("password_field", [0, 0, 0, 0]))
    return count_dots(frame, box) == int(want)


def fill_password(session: GameSession, frame: np.ndarray, cfg: dict[str, Any]) -> bool:
    """点进密码框 → 清空 → 投递密码 → 用圆点数量确认。"""
    x, y, w, h = (int(v) for v in cfg.get("password_field", [0, 0, 0, 0]))
    secret = str(cfg.get("password", ""))
    session.click_client(x + w // 2, y + h // 2)
    post_backspace(session.info.hwnd, int(cfg.get("clear_backspaces", 40)))
    post_text(session.info.hwnd, secret, delay_ms=int(cfg.get("key_delay_ms", 60)))
    # 圆点渲染有几帧延迟，多试几次再判失败
    for _ in range(int(cfg.get("verify_tries", 4))):
        time.sleep(float(cfg.get("verify_settle_s", 0.35)))
        if password_ok(session.grab(), cfg, len(secret)):
            return True
    return False


def submit(session: GameSession, cfg: dict[str, Any], template: np.ndarray | None = None) -> None:
    """点「登录」：模板命中就点匹配位置，否则用配置坐标兜底。"""
    if template is not None and cfg.get("login_template_threshold"):
        match = best_match(session.grab(), template, float(cfg["login_template_threshold"]))
        if match is not None:
            session.click_match(match)
            return
    point = cfg.get("login_button")
    if not point:
        raise RuntimeError("既没匹配到「登录」按钮，也没有配置 login.login_button")
    session.click_client(int(point[0]), int(point[1]))
