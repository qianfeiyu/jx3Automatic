"""登录编排：把启动器 / 登录 / 选角三个阶段串起来，按 decide() 的判定推进。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
import win32gui

from jx3auto.core.run import (
    Shots,
    TaskResult,
    elevation_error,
    new_run_dir,
    project_root,
    resolve_template,
)
from jx3auto.core.session import GameSession, find_game_window
from jx3auto.core.window import list_windows, set_topmost
from jx3auto.core.vision import annotate, best_match, load_template
from jx3auto.features.login import charselect, launcher, loginform
from jx3auto.features.login.decide import Budgets, Decision, Observation, decide
from jx3auto.features.popups import close_login_popups

EXPECTED_CLIENT = (2560, 1351)


class DryRunStop(RuntimeError):
    """dry-run 模式下走到第一个会点击的动作时抛出，用正常结果收尾。"""


def client_size_ok(size: tuple[int, int], expected: tuple[int, int]) -> bool:
    return (int(size[0]), int(size[1])) == (int(expected[0]), int(expected[1]))


def queue_elapsed(now_ts: float, clicked_at: float | None) -> float:
    if clicked_at is None:
        return 0.0
    return max(0.0, float(now_ts) - float(clicked_at))


def match_error(frame: np.ndarray, cfg: dict[str, Any], templates: dict[str, Any] | None = None) -> str | None:
    """命中异常提示模板就返回它的 key（already_online / disconnected / maintenance）。"""
    if not templates:
        return None
    threshold = float(cfg.get("threshold", 0.85))
    for key in ("maintenance", "disconnected", "already_online"):
        template = templates.get(key)
        if template is not None and best_match(frame, template, threshold) is not None:
            return key
    return None


def observe_errors(frame: np.ndarray, config: dict[str, Any]) -> str | None:
    """按整份配置检查异常提示（供编排层调用）。"""
    return match_error(frame, config.get("login", {}))


class LoginLoop:
    """每一步做一次观察 + 一次动作；状态都在实例上。"""

    def __init__(
        self,
        config: dict[str, Any],
        dry_run: bool,
        stop_after: str | None,
        resume: bool,
        log: Callable[[str], None],
        run_dir: Path,
        shots: Shots,
    ) -> None:
        self.config = config
        self.cfg = config.get("login", {})
        self.input_cfg = config.get("input", {})
        self.dry_run = dry_run
        self.stop_after = stop_after
        self.resume = resume
        self.log = log
        self.run_dir = run_dir
        self.shots = shots

        self.threshold = float(self.cfg.get("threshold", 0.85))
        self.per_template = {
            str(k): float(v) for k, v in (self.cfg.get("template_thresholds") or {}).items()
        }
        self.timeouts = self.cfg.get("timeouts", {})
        self.budgets = Budgets(queue_s=float(self.timeouts.get("queue_s", 120.0)))
        self.templates = self._load_templates(config)
        self.stage = "launcher"
        self.clicked_login = False
        self.login_clicked_at: float | None = None
        self.clicked_enter_at: float | None = None
        self.loading_since: float | None = None
        self._coord_checked_at = 0.0
        self._coord_last = False
        self.window_cfg = config.get("window", {})
        # 冷启动时游戏客户端还不存在，会话要等到它出现再建
        self.session: GameSession | None = None
        self.launcher_session: GameSession | None = None
        self._ensure_session()

    # --- 会话 -------------------------------------------------------------
    def _ensure_session(self) -> GameSession | None:
        """拿到（或重建）游戏客户端会话；客户端还没起来就返回 None。"""
        if self.session is not None:
            if win32gui.IsWindow(self.session.info.hwnd):
                return self.session
            self.session = None
        info = self._find_client()
        if info is None:
            return None
        session = GameSession(info, self.input_cfg)
        session.refresh()
        focused = session.focus()
        if not focused:
            set_topmost(session.info.hwnd, True)
            focused = session.focus()
            set_topmost(session.info.hwnd, False)
        if not focused:
            self.log("警告：游戏窗口没能切到前台，截图可能被别的窗口挡住")
        size = (session.info.width, session.info.height)
        if not client_size_ok(size, tuple(self.cfg.get("expect_client", EXPECTED_CLIENT))):
            raise RuntimeError(f"客户区尺寸 {size} 与预期不符，已中止（模板按 2560×1351 裁的）")
        time.sleep(0.3)
        self.session = session
        return session

    # --- 模板 -------------------------------------------------------------
    def _load_templates(self, config: dict[str, Any]) -> dict[str, Any]:
        root = project_root()
        names = self.cfg.get("templates", {})
        out: dict[str, Any] = {}
        missing: list[str] = []
        for key in (
            "start_button",
            "updating",
            "login_form",
            "enter_game",
            "hud",
            "already_online",
            "disconnected",
            "maintenance",
        ):
            name = names.get(key)
            if not name:
                out[key] = None
                continue
            try:
                out[key] = load_template(resolve_template(root, name))
            except FileNotFoundError:
                out[key] = None
                if key in ("start_button", "login_form", "enter_game", "hud"):
                    missing.append(name)
        char_name = charselect.character_template(self.cfg)
        try:
            out["character"] = load_template(resolve_template(root, char_name))
        except FileNotFoundError:
            out["character"] = None
            missing.append(char_name)
        self.missing = missing
        if missing:
            self.log("缺少模板（相关阶段会跳过或报错）：" + "、".join(missing))
        return out

    def _find_client(self):
        """按进程名 + 客户区尺寸认游戏客户端（启动器标题也含「剑网3」，不能只看标题）。"""
        expected = tuple(int(v) for v in self.cfg.get("expect_client", EXPECTED_CLIENT))
        for info in list_windows(min_client=(1200, 700)):
            process = (info.process or "").casefold()
            if not process.startswith("jx3client"):
                continue
            if (info.width, info.height) == expected:
                return info
        return None

    def _client_running(self) -> bool:
        """只要有 JX3Client 进程就算在跑（加载中窗口尺寸还没到位，不能只看尺寸）。"""
        for info in list_windows(min_client=(200, 200)):
            if (info.process or "").casefold().startswith("jx3client"):
                return True
        return False

    def thr(self, key: str) -> float:
        """单个模板可以有自己的阈值（背景会变的界面用低一点的）。"""
        return float(self.per_template.get(key, self.threshold))

    # --- 一步 -------------------------------------------------------------
    def _in_world(self, frame: np.ndarray | None) -> bool:
        """能不能读到「当前位置」坐标——能读到就说明人在图里。

        为什么不只看 HUD 模板：2026-11-29 实测进世界后 hud 图标没匹配上，
        decide 就一直判「客户端正在加载」，陷入死循环（跑满 10 分钟还在转）。
        坐标通道是常开的，读得到就是最硬的证据；读不到就放弃，避免每帧都做重检测。
        """
        if frame is None:
            return False
        now = time.time()
        # 按时间节流（不是设次数上限）：加载阶段读不到很正常，但真进世界时必须还能试
        if now - self._coord_checked_at < 2.0:
            return self._coord_last
        self._coord_checked_at = now
        try:
            from ..flight.coords import read_coords

            self._coord_last = read_coords(frame) is not None
        except Exception:  # noqa: BLE001 - 坐标通道坏了也不能卡住登录
            self._coord_last = False
        return self._coord_last

    def observe(self, frame: np.ndarray | None) -> Observation:
        if self.resume:
            return Observation(
                hud=frame is not None
                and self.templates.get("hud") is not None
                and best_match(frame, self.templates["hud"], self.thr("hud")) is not None,
                queue_elapsed_s=queue_elapsed(time.time(), self.clicked_enter_at),
            )

        client_running = self._client_running()
        launcher_info = None
        if not client_running:
            launcher_info = launcher._find_launcher(str(self.cfg.get("launcher_title", "剑网3系列启动器")))
        visible = bool(launcher_info) and bool(win32gui.IsWindowVisible(launcher_info.hwnd))
        state = "unknown"
        if visible and launcher_info is not None:
            # 必须用启动器自己的画面判断，不能用游戏窗口的截图
            if self.launcher_session is None:
                self.launcher_session = GameSession(launcher_info, self.input_cfg)
            # 启动器可能被别的窗口盖住，抓图前先切到前台
            self.launcher_session.focus()
            time.sleep(0.15)
            state = launcher.launcher_state(
                self.launcher_session.grab(), self.templates, self.threshold
            )

        def hit(key: str) -> bool:
            template = self.templates.get(key)
            if frame is None or template is None:
                return False
            return best_match(frame, template, self.thr(key)) is not None

        return Observation(
            launcher_visible=visible,
            start_button=state == "ready",
            updating=state == "updating",
            login_form=hit("login_form"),
            char_select=hit("character") or (frame is not None and charselect.enter_game_visible(frame)),
            hud=hit("hud"),
            in_world=self._in_world(frame),
            client_running=client_running,
            error=match_error(frame, self.cfg, self.templates) if frame is not None else None,
            queue_elapsed_s=queue_elapsed(time.time(), self.clicked_enter_at),
        )

    def step(self) -> Decision:
        session = self._ensure_session()
        frame = session.grab() if session is not None else None
        if session is not None and not self.dry_run:
            # 进世界后先关「热点推送」等模态弹窗：它们会挡住 HUD，让登录流程一直以为没进世界
            frame = close_login_popups(
                session, project_root(), self.config, self.dry_run, self.shots.save, self.log
            ).frame
        obs = self.observe(frame)
        decision = decide(obs, self.budgets)
        self.apply(decision, frame)
        return decision

    def apply(self, decision: Decision, frame: np.ndarray) -> None:
        action = decision.action
        if action != "wait_loading":
            self.loading_since = None
        if action in ("done", "stop", "queue_wait"):
            return
        if self.dry_run and action not in ("launch_launcher", "show_launcher", "wait_update"):
            raise DryRunStop(f"dry-run：走到 {self.stage} 阶段，下一步要 {action}，未执行")

        if action == "launch_launcher" or action == "show_launcher":
            self.log("准备启动器")
            info = launcher.ensure_launcher(self.config, log=self.log)
            self.launcher_session = GameSession(info, self.input_cfg)
            self.stage = "launcher"
        elif action == "click_start":
            if self._client_running():
                # 已经有一个客户端在跑，绝不再起第二个（会「该账号正在被使用」）
                self.log("游戏客户端已经在运行，跳过点「开始游戏」")
                self.stage = "loading"
                return
            if self.launcher_session is None:
                info = launcher.ensure_launcher(self.config, log=self.log)
                self.launcher_session = GameSession(info, self.input_cfg)
            lframe = self.launcher_session.grab()
            self.shots.save("01_launcher.png", lframe)
            match = best_match(lframe, self.templates["start_button"], self.threshold)
            if match is None:
                raise RuntimeError("启动器画面里找不到「开始游戏」按钮")
            self.log("点「开始游戏」")
            self.launcher_session.click_match(match)
            # 启动器留在前台会盖住游戏客户端，点完就最小化
            try:
                win32gui.ShowWindow(self.launcher_session.info.hwnd, 6)  # SW_MINIMIZE
            except Exception:
                pass
            time.sleep(float(self.cfg.get("after_start_s", 3.0)))
            self.stage = "loading"
        elif action == "wait_update":
            self.log("启动器还没就绪（可能在更新）")
            time.sleep(float(self.cfg.get("update_poll_s", 2.0)))
        elif action == "wait_loading":
            # 客户端在跑但一直没进任何已知界面：按 loading_s 兜住，别无限转
            if self.loading_since is None:
                self.loading_since = time.time()
            waited = time.time() - self.loading_since
            limit = float(self.timeouts.get("loading_s", 180.0))
            if waited > limit:
                raise RuntimeError(
                    f"客户端 {limit:.0f}s 仍未进世界（既没匹配到 HUD 也没读到坐标）"
                )
            time.sleep(float(self.cfg.get("poll_s", 1.0)))
        elif action == "fill_form":
            self.stage = "form"
            if self.clicked_login:
                waited = time.time() - (self.login_clicked_at or 0.0)
                limit = float(self.cfg.get("timeouts", {}).get("login_s", 45.0))
                if waited > limit:
                    raise RuntimeError(
                        f"点了登录后 {limit:.0f}s 仍停在登录页（密码错误 / 需要验证码 / 账号被占用？）"
                    )
                time.sleep(1.0)
                return
            ok = loginform.fill_password(self.session, frame, self.cfg)
            if not ok:
                self.log("圆点数量不对，清空重打一次")
                ok = loginform.fill_password(self.session, frame, self.cfg)
            if not ok:
                raise RuntimeError("密码投递后圆点数量不符")
            self.log("密码已投递，点「登录」")
            loginform.submit(self.session, self.cfg, self.templates.get("login_button"))
            self.clicked_login = True
            self.login_clicked_at = time.time()
            time.sleep(float(self.cfg.get("after_login_s", 4.0)))
        elif action == "pick_character":
            self.stage = "select"
            # 选角列表有渲染动画：刚切到这一屏时列表可能还是空的，单次判定会误报
            # 「没找到角色」（2026-11-29 实测：同一张截图后续匹配是 1.000）。
            picked = False
            attempts = int(self.cfg.get("char_select_retries", 6))
            for attempt in range(1, attempts + 1):
                frame = self.session.grab()
                picked = charselect.pick_character(
                    self.session, frame, self.templates.get("character"), self.threshold
                )
                if not picked:
                    row = charselect.find_character_row(frame, str(self.cfg.get("character", "")))
                    if row is not None:
                        self.log(f"模板没命中，OCR 找到角色行 {row}，点它")
                        self.session.click_client(*row)
                        picked = True
                if picked:
                    break
                if attempt < attempts:
                    self.log(f"角色列表还没出现（第 {attempt}/{attempts} 次），等一下重试")
                    time.sleep(1.0)
            if not picked:
                raise RuntimeError(f"选角列表里没找到角色 {self.cfg.get('character')!r}")
            self.log(f"选中角色 {self.cfg.get('character')}")
            time.sleep(0.8)
            # 选完角色直接点「进入游戏」——停在这一屏不动会一直轮流点角色
            if not charselect.enter_game(
                self.session, self.cfg, self.templates.get("enter_game"), self.threshold
            ):
                raise RuntimeError("点不到「进入游戏」")
            self.clicked_enter_at = time.time()
            self.log("已点「进入游戏」，等进世界")
            self.stage = "enter"
            time.sleep(float(self.cfg.get("after_enter_s", 5.0)))
        elif action == "enter_game":
            self.stage = "enter"
            if not charselect.enter_game(
                self.session, self.cfg, self.templates.get("enter_game"), self.threshold
            ):
                raise RuntimeError("点不到「进入游戏」")
            self.clicked_enter_at = time.time()
            self.log("已点「进入游戏」")

    def close(self) -> None:
        """目前没有长连接要断；留给以后。"""
        return None


def run(
    config: dict[str, Any],
    dry_run: bool | None = None,
    stop_after: str | None = None,
    resume: bool = False,
    log: Callable[[str], None] = print,
) -> TaskResult:
    cfg = config.get("login", {})
    if dry_run is None:
        dry_run = bool(cfg.get("dry_run", False))

    root = project_root()
    run_dir = new_run_dir(root, "login")
    shots = Shots(run_dir)

    if not dry_run:
        error = elevation_error()
        if error:
            return TaskResult(False, error, run_dir, shots.paths)

    loop = None
    try:
        loop = LoginLoop(
            config=config,
            dry_run=dry_run,
            stop_after=stop_after,
            resume=resume,
            log=log,
            run_dir=run_dir,
            shots=shots,
        )
    except Exception as error:  # noqa: BLE001 - 初始化失败也走结果对象
        return TaskResult(False, f"已停止：{error}", run_dir, shots.paths)
    started = time.time()
    max_run = float(cfg.get("max_run_s", 420.0))
    try:
        while True:
            if time.time() - started > max_run:
                return TaskResult(
                    False, f"已停止：整体超过 {max_run:.0f}s 还没完成", run_dir, shots.paths
                )
            decision = loop.step()
            stage = getattr(loop, "stage", None)
            if stop_after and stage == stop_after:
                return TaskResult(True, f"已停在 {stop_after} 阶段", run_dir, shots.paths)
            if decision.action == "queue_wait":
                return TaskResult(True, f"排队中：{decision.reason}", run_dir, shots.paths)
            if decision.action == "stop":
                return TaskResult(False, f"已停止：{decision.reason}", run_dir, shots.paths)
            if decision.action == "done":
                message = "登录完成" if getattr(loop, "clicked_login", False) else "已经在游戏里"
                return TaskResult(True, message, run_dir, shots.paths)
            time.sleep(float(cfg.get("poll_s", 1.0)))
    except DryRunStop as stop:
        return TaskResult(True, str(stop), run_dir, shots.paths)
    except Exception as error:  # noqa: BLE001 - 对外统一成结果
        if loop.session is not None:
            try:
                shots.save("99_stopped.png", loop.session.grab())
            except Exception:
                pass
        return TaskResult(False, f"已停止：{error}", run_dir, shots.paths)
    finally:
        loop.close()
