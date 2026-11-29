"""登录流程的阶段判定：纯函数，方便单测。

输入是「这一帧看到了什么」，输出是「下一步该做什么」。所有窗口/输入副作用都在
调用方，这里只做判断，所以能用表驱动的单元测试钉住每一条分支。
"""

from __future__ import annotations

from dataclasses import dataclass

ACTION_DONE = "done"
ACTION_STOP = "stop"
ACTION_QUEUE_WAIT = "queue_wait"
ACTION_LAUNCH_LAUNCHER = "launch_launcher"
ACTION_SHOW_LAUNCHER = "show_launcher"
ACTION_CLICK_START = "click_start"
ACTION_WAIT_UPDATE = "wait_update"
ACTION_FILL_FORM = "fill_form"
ACTION_CLICK_LOGIN = "click_login"
ACTION_PICK_CHARACTER = "pick_character"
ACTION_ENTER_GAME = "enter_game"
ACTION_WAIT_LOADING = "wait_loading"


@dataclass(frozen=True)
class Observation:
    launcher_visible: bool = False
    start_button: bool = False
    updating: bool = False
    login_form: bool = False
    char_select: bool = False
    hud: bool = False
    # 读得到「当前位置」坐标 → 已经在世界里（比 HUD 图标可靠，2026-11-29 踩坑）
    in_world: bool = False
    client_running: bool = False
    error: str | None = None
    queue_elapsed_s: float = 0.0


@dataclass(frozen=True)
class Budgets:
    queue_s: float = 120.0


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str = ""


def decide(obs: Observation, budgets: Budgets | None = None) -> Decision:
    """按固定优先级判断下一步（顺序即优先级，改顺序要先改测试）。"""
    budgets = budgets or Budgets()

    if obs.hud:
        return Decision(ACTION_DONE, "hud 可见，已经在世界里")
    if obs.in_world:
        return Decision(ACTION_DONE, "读到坐标，已经在世界里")
    if obs.error:
        return Decision(ACTION_STOP, f"出现异常提示：{obs.error}")

    # 游戏已经在登录页/选角页时，不要再动启动器
    if obs.login_form:
        return Decision(ACTION_FILL_FORM, "登录界面")
    if obs.char_select:
        return Decision(ACTION_PICK_CHARACTER, "选角界面")

    # 客户端进程在跑但还没到任何已知界面 → 正在加载，等着
    if obs.client_running and not obs.launcher_visible:
        return Decision(ACTION_WAIT_LOADING, "客户端正在加载")

    if obs.launcher_visible:
        if obs.start_button:
            return Decision(ACTION_CLICK_START, "启动器就绪")
        if obs.updating:
            return Decision(ACTION_WAIT_UPDATE, "启动器正在更新")
        return Decision(ACTION_WAIT_UPDATE, "启动器可见但还没就绪")
    if obs.queue_elapsed_s > budgets.queue_s:
        return Decision(ACTION_QUEUE_WAIT, f"等待超过 {budgets.queue_s:.0f}s，需要人来定")

    return Decision(ACTION_LAUNCH_LAUNCHER, "没看到启动器，把它拉起来")
