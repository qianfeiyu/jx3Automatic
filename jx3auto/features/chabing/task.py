"""自动获取茶饼：红尘侠影 → 每日茶饼。

打开路径是鼠标悬浮右下角「角色」图标 → 弹出菜单 → 点「红尘侠影」，进去以后
点面板顶栏的「每日茶饼」按钮即可领取，再点面板右上角 X 关闭。

注意两点（都是实测结论）：
- 游戏会过滤注入的键盘，所以打开面板一律走鼠标；
- 模块开头会随机等 0..``pre_delay_s`` 秒，避免和签到之类的动作连得太快。
"""

from __future__ import annotations

import random
import time
from typing import Any, Callable

from jx3auto.core.input import ESC, hotkey, post_hotkey
from jx3auto.core.run import (
    Shots,
    TaskResult,
    elevation_error,
    new_run_dir,
    project_root,
    resolve_template,
    wait_for_template,
)
from jx3auto.core.session import GameSession, find_game_window
from jx3auto.core.vision import annotate, best_match, load_template
from jx3auto.features.popups import close_login_popups


def run(
    config: dict[str, Any],
    dry_run: bool | None = None,
    log: Callable[[str], None] = print,
) -> TaskResult:
    cfg = config.get("chabing", {})
    if dry_run is None:
        dry_run = bool(cfg.get("dry_run", False))

    entry_hotkey = str(cfg.get("hotkey", "ctrl+c"))
    threshold = float(cfg.get("threshold", 0.85))
    pre_delay = float(cfg.get("pre_delay_s", 5.0))
    open_wait = float(cfg.get("open_wait_s", 1.5))
    open_timeout = float(cfg.get("open_timeout_s", 4.0))
    claim_wait = float(cfg.get("claim_wait_s", 1.5))
    close_wait = float(cfg.get("close_wait_s", 1.0))
    close_tries = max(1, int(cfg.get("close_tries", 3)))
    icon_offset = cfg.get("icon_offset", [25, 24])

    root = project_root()
    run_dir = new_run_dir(root, "chabing")
    shots = Shots(run_dir)

    if not dry_run:
        error = elevation_error()
        if error:
            return TaskResult(False, error, run_dir, shots.paths)
        delay = random.uniform(0.0, max(0.0, pre_delay))
        log(f"随机延迟 {delay:.1f}s（上限 {pre_delay:.0f}s），避免和上一个动作连太快")
        time.sleep(delay)

    session = GameSession(find_game_window(config.get("window", {})), config.get("input", {}))
    log(f"窗口: {session.describe()}")
    focused = session.focus()
    session.refresh()
    log(f"前台: {'是' if focused else '否'}")
    if not focused and not dry_run:
        return TaskResult(False, "无法把游戏窗口切到前台，已中止", run_dir, shots.paths)

    frame = session.grab()
    shots.save("00_base.png", frame)

    # 登录弹窗同样是模态的，先清掉
    popup = close_login_popups(session, root, config, dry_run=dry_run, save=shots.save, log=log)
    frame = popup.frame

    def load_optional(key: str):
        name = str(cfg.get(key) or "").strip()
        return load_template(resolve_template(root, name)) if name else None

    icon_tpl = load_template(resolve_template(root, cfg.get("icon_template", "chabing/daily_button")))
    claimed_tpl = load_optional("claimed_template")
    marker_tpl = load_optional("panel_template")

    def panel_open(image) -> bool:
        """红尘侠影面板是否开着：优先用「江湖侠客」标签判断（按钮文字会变）。"""
        if marker_tpl is not None:
            return best_match(image, marker_tpl, threshold) is not None
        if best_match(image, icon_tpl, threshold) is not None:
            return True
        return claimed_tpl is not None and best_match(image, claimed_tpl, threshold) is not None

    icon = best_match(frame, icon_tpl, threshold)

    if not panel_open(frame):
        if dry_run:
            return TaskResult(
                True,
                "[dry-run] 红尘侠影未打开，将用鼠标打开面板再点「每日茶饼」",
                run_dir,
                shots.paths,
            )
        anchor = cfg.get("cursor_anchor", [1280, 675])
        key_hold = int(cfg.get("key_hold_ms", 120))
        key_gap = int(cfg.get("key_gap_ms", 40))
        open_tpl = load_optional("open_template")
        open_click = cfg.get("open_click")
        open_hover = cfg.get("open_hover")
        menu_tpl = load_optional("menu_template")
        menu_wait = float(cfg.get("menu_wait_s", 1.2))

        # 0) HUD 悬浮菜单：光标移到入口图标上，菜单里点「红尘侠影」
        if open_hover:
            hx, hy = int(open_hover[0]), int(open_hover[1])
            log(f"悬浮 HUD 入口 ({hx},{hy}) 等菜单")
            session.move_client(hx, hy)
            time.sleep(menu_wait)
            frame = session.grab()
            shots.save("01_menu.png", frame)
            menu = best_match(frame, menu_tpl, threshold) if menu_tpl is not None else None
            if menu is not None:
                log(f"点菜单项 {menu.center}")
                session.click_match(menu)
                time.sleep(open_wait)
                frame = session.grab()
            elif menu_tpl is None:
                log("未配置 menu_template：已保存 01_menu.png，请据此裁菜单模板")

        # 1) 入口按钮模板
        if not panel_open(frame) and open_tpl is not None:
            opening = best_match(frame, open_tpl, threshold)
            if opening is not None:
                log(f"点击入口 {opening.center}")
                session.click_match(opening)
                time.sleep(open_wait)
                frame = session.grab()

        # 2) 固定坐标
        if not panel_open(frame) and open_click:
            ox, oy = int(open_click[0]), int(open_click[1])
            log(f"点击固定入口 ({ox},{oy})")
            session.click_client(ox, oy)
            time.sleep(open_wait)
            frame = session.grab()

        # 3) 退路：快捷键（游戏通常忽略注入键盘，留作兜底）
        if not panel_open(frame):
            for strategy in cfg.get("key_strategies", ["send", "post"]):
                if strategy == "post":
                    log(f"按 {entry_hotkey}（投递窗口消息）")
                    post_hotkey(session.info.hwnd, entry_hotkey, hold_ms=key_hold)
                else:
                    log(f"按 {entry_hotkey}（SendInput）")
                    session.move_client(int(anchor[0]), int(anchor[1]))
                    time.sleep(0.25)
                    hotkey(entry_hotkey, hold_ms=key_hold, gap_ms=key_gap)
                time.sleep(open_wait)
                frame = session.grab()
                if panel_open(frame):
                    break
                shots.save(f"01_no_panel_{strategy}.png", frame)

        if not panel_open(frame):
            shots.save("01_no_panel.png", frame)
            return TaskResult(False, "没能打开红尘侠影面板", run_dir, shots.paths)

        icon = best_match(frame, icon_tpl, threshold)
        shots.save("02_panel_open.png", annotate(frame, [icon] if icon else [], "chabing"))
    else:
        shots.save("01_already_open.png", frame)

    def close_panel() -> bool:
        close_click = cfg.get("close_click")
        frame_now = session.grab()
        if not panel_open(frame_now):
            shots.save("05_closed.png", frame_now)
            return True
        if close_click:
            for attempt in range(1, close_tries + 1):
                log(f"点面板 X ({close_click[0]},{close_click[1]}) 第 {attempt}/{close_tries} 次")
                session.click_client(int(close_click[0]), int(close_click[1]))
                time.sleep(close_wait)
                frame_now = session.grab()
                shots.save(f"05_closed_{attempt}.png", frame_now)
                if not panel_open(frame_now):
                    return True
            return False
        for attempt in range(1, close_tries + 1):
            log(f"ESC 关闭面板 第 {attempt}/{close_tries} 次")
            session.press(ESC)
            time.sleep(close_wait)
            frame_now = session.grab()
            shots.save(f"05_closed_{attempt}.png", frame_now)
            if not panel_open(frame_now):
                return True
        return False

    # 已经领过：按钮文字变成「今日已领」
    already = best_match(frame, claimed_tpl, threshold) if claimed_tpl is not None else None
    if already is not None:
        shots.save("03_already_claimed.png", annotate(frame, [already], "claimed"))
        if dry_run:
            return TaskResult(True, "[dry-run] 今日茶饼已领过，将关闭面板", run_dir, shots.paths)
        closed = close_panel()
        message = "今日茶饼已经领过，别忘了用" + ("（面板已关闭）" if closed else "（面板没关掉）")
        return TaskResult(True, message, run_dir, shots.paths)

    if icon is None:
        shots.save("03_no_button.png", frame)
        closed = close_panel()
        return TaskResult(
            False,
            "面板里没找到「每日茶饼」按钮" + ("，面板已关闭" if closed else "（面板没关掉）"),
            run_dir,
            shots.paths,
        )

    click_x = icon.x + int(icon_offset[0])
    click_y = icon.y + int(icon_offset[1])
    if dry_run:
        return TaskResult(
            True,
            f"[dry-run] 将点击「每日茶饼」({click_x},{click_y})",
            run_dir,
            shots.paths,
        )

    log(f"点击「每日茶饼」({click_x},{click_y})")
    session.click_client(click_x, click_y)
    time.sleep(claim_wait)
    frame = session.grab()
    shots.save("04_after_click.png", frame)

    claimed = best_match(frame, claimed_tpl, threshold) if claimed_tpl is not None else None
    if claimed is not None:
        shots.save("04_claimed.png", annotate(frame, [claimed], "claimed"))

    closed = close_panel()
    if claimed is not None:
        message = "茶饼已领，别忘了用" + ("（面板已关闭）" if closed else "（面板没关掉）")
    else:
        message = "已点击「每日茶饼」，但没看到「今日已领」，别忘了确认" + (
            "（面板已关闭）" if closed else "（面板没关掉）"
        )
    return TaskResult(claimed is not None, message, run_dir, shots.paths)
