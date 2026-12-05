"""神行千里传送：技能栏图标 → 搜索地名 → 建议项 → （阵营争夺区确认）→ 传送点 → 10s 读条。

流程（用户 2026-10-29 口述 + 实测）：

1. 点技能栏第一个图标，打开「神行足迹」世界地图；
2. 点左上搜索框，输入目的地名（WM_CHAR 投递，绕过被过滤的键盘注入）；
3. 点搜索建议（第一项）；
4. 目的地是阵营争夺区时会弹「确定 / 取消」，点确定；确认后进入该地图的传送点选择；
5. 点金色传送点（如太极广场）；
6. 10 秒读条 + 过图即到达。

坐标都是客户区坐标（2560×1351 布局），按目的地在 config 的 ``shenxing`` 段配置。
"""

from __future__ import annotations

import time
from typing import Any, Callable

from jx3auto.core.input import post_backspace, post_text
from jx3auto.core.run import (
    Shots,
    TaskResult,
    elevation_error,
    new_run_dir,
    project_root,
    resolve_template,
)
from jx3auto.core.session import GameSession, find_game_window
from jx3auto.core.ocr import find_text, has_text
from jx3auto.core.vision import best_match, load_template

def _wait_for_text(session: GameSession, text: str, timeout_s: float,
                    region: tuple[int, int, int, int] | None = None,
                    interval_s: float = 0.8) -> "np.ndarray | None":
    """轮询直到 OCR 认到指定文字，返回那一帧；超时返回 None。"""
    import numpy as np
    deadline = time.time() + max(0.1, timeout_s)
    last: np.ndarray | None = None
    while True:
        frame = session.grab()
        last = frame
        if has_text(frame, text, region):
            return frame
        if time.time() > deadline:
            return None
        time.sleep(interval_s)


Point = tuple[int, int]

# 神行足迹标题在面板顶部；确认框「你确定要去…」在中部（2026-12-05 OCR 实测坐标）
TITLE_REGION = (0, 0, 2560, 160)
CONFIRM_REGION = (600, 540, 1400, 300)


def _pair(value: Any, default: Point | None = None) -> Point | None:
    """把 [x, y] 转成整数元组；缺省或格式不对时用 default。"""
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return int(value[0]), int(value[1])
    return default


def run(
    config: dict[str, Any],
    target: str | None = None,
    dry_run: bool | None = None,
    log: Callable[[str], None] = print,
) -> TaskResult:
    cfg = config.get("shenxing", {})
    if dry_run is None:
        dry_run = bool(cfg.get("dry_run", False))

    root = project_root()
    run_dir = new_run_dir(root, "shenxing")
    shots = Shots(run_dir)

    if not dry_run:
        error = elevation_error()
        if error:
            return TaskResult(False, error, run_dir, shots.paths)

    key = target or cfg.get("default")
    dests = cfg.get("destinations") or {}
    if key not in dests:
        return TaskResult(False, f"未知目的地 {key!r}，可选：{', '.join(map(str, dests))}", run_dir, shots.paths)
    dest = dests[key] or {}
    search = str(dest.get("search") or key)

    icon = _pair(cfg.get("icon"), (1638, 1196))
    search_box = _pair(cfg.get("search_box"), (614, 91))
    suggestion = _pair(cfg.get("suggestion"), (630, 129))
    point = _pair(dest.get("teleport_point"))

    threshold = float(cfg.get("panel_threshold", 0.85))
    panel_timeout = float(cfg.get("panel_timeout_s", 6.0))
    type_delay = int(cfg.get("type_delay_ms", 80))
    suggest_wait = float(cfg.get("suggest_wait_s", 1.2))
    after_suggest = float(cfg.get("after_suggest_s", 1.5))
    confirm_wait = float(cfg.get("confirm_wait_s", 1.2))
    after_point = float(cfg.get("after_point_s", 1.2))
    cast_s = float(cfg.get("cast_s", 10.0))
    after_cast = float(cfg.get("after_cast_s", 4.0))

    session = GameSession(find_game_window(config.get("window", {})), config.get("input", {}))
    log(f"窗口: {session.describe()}")
    focused = session.focus()
    session.refresh()
    log(f"前台: {'是' if focused else '否'}")
    if not focused and not dry_run:
        return TaskResult(False, "无法把游戏窗口切到前台，已中止", run_dir, shots.paths)

    frame = session.grab()
    shots.save("00_base.png", frame)

    consume_tpl = None
    consume_name = cfg.get("consume_template", "")
    if consume_name:
        try:
            consume_tpl = load_template(resolve_template(root, consume_name))
        except FileNotFoundError:
            consume_tpl = None

    # 1. 打开面板（已开着就关掉重开，确保回到世界地图顶层）
    # 标题用 OCR 认（模板会漂，panel_title 已经堆到 old4）
    if has_text(frame, "神行足迹", TITLE_REGION):
        log("面板已打开，先关掉重开，确保从世界地图开始")
        session.click_client(*icon)
        time.sleep(0.8)
    log(f"点击神行千里图标 {icon}")
    session.click_client(*icon)
    panel_frame = _wait_for_text(session, "神行足迹", panel_timeout, region=TITLE_REGION)
    if panel_frame is not None:
        shots.save("01_panel.png", panel_frame)
    if panel_frame is None:
        return TaskResult(False, "神行千里面板未打开（没找到「神行足迹」标题）", run_dir, shots.paths)

    if dry_run:
        # dry-run 不传送；把面板关掉，避免挡着
        session.click_client(*icon)
        return TaskResult(True, f"[dry-run] 神行千里面板已打开，目标 {key}", run_dir, shots.paths)

    # 2. 搜索框输入目的地（先退格清掉上次残留）
    # 面板刚打开还有展开动画，等稳定再点，否则搜索框可能还没进入可交互状态
    time.sleep(float(cfg.get("panel_settle_s", 1.2)))
    log(f"双击搜索框 {search_box}，输入 {search!r}")
    # 搜索框要双击才进入编辑状态（单击只会选中面板）
    session.click_client(*search_box)
    time.sleep(0.08)
    session.click_client(*search_box)
    time.sleep(0.4)
    post_backspace(session.info.hwnd, int(cfg.get("clear_backspaces", 12)))
    time.sleep(0.2)
    post_text(session.info.hwnd, search, delay_ms=type_delay)
    time.sleep(suggest_wait)

    # 3. 点第一项搜索建议
    log(f"点击搜索建议 {suggestion}")
    session.click_client(*suggestion)
    time.sleep(after_suggest)

    # 4. 阵营争夺区确认框（有就点确定）
    frame = session.grab()
    shots.save("02_after_suggest.png", frame)
    confirmed = False
    if has_text(frame, "你确定要去", CONFIRM_REGION):
        ok = find_text(frame, "确定", CONFIRM_REGION, exact=True)
        if ok is not None:
            confirmed = True
            log(f"出现确认框，点「确定」 {ok}")
            session.click_client(*ok)
            time.sleep(confirm_wait)

    # 5. 确认后进入该地图的传送点选择；安全区则已经直接开始读条（这时不能乱点，会打断）
    if confirmed and point:
        log(f"点击传送点 {point}")
        session.click_client(*point)
        time.sleep(after_point)
        frame = session.grab()
        shots.save("03_point.png", frame)
        # 神行千里在冷却时，会弹「消耗并神行」的重置界面：按约定直接停流程，通知用户
        if consume_tpl is not None and best_match(frame, consume_tpl, threshold) is not None:
            return TaskResult(
                False,
                "神行千里冷却中（15 分钟）：出现「消耗并神行」重置界面，流程已停止，等你处理。",
                run_dir,
                shots.paths,
            )

    # 6. 等 10 秒读条 + 过图
    log(f"等待神行千里读条 {cast_s:.0f}s + 过图")
    time.sleep(cast_s + after_cast)

    # 7. 校验：面板应已关闭
    frame = session.grab()
    shots.save("04_arrived.png", frame)
    if has_text(frame, "神行足迹", TITLE_REGION):
        return TaskResult(False, "传送后神行千里面板仍在（可能没点中传送点，或确认框没处理）", run_dir, shots.paths)

    label = dest.get("name") or key
    return TaskResult(True, f"神行千里完成：{label}", run_dir, shots.paths)
