"""执行器：把模型输出变成按键 / 转向，并判断落地。"""

from __future__ import annotations

import time
from collections import deque
from typing import Callable

import torch

from jx3auto.features.flight.dataset import Action

SPACE_HOLD_MS = 150
SHIFT_HOLD_MS = 150
TURN_ATTEMPTS = 3
LANDING_WINDOW_S = 0.5
LANDING_Z_EPS = 0.5


class Pilot:
    def __init__(
        self,
        model,
        kb,
        mouse,
        frame_fn: Callable,
        state_fn: Callable,
        coord_fn: Callable,
        *,
        angle_fn: Callable[[], float] | None = None,
        clock: Callable[[], float] = time.time,
        device: str = "cpu",
    ) -> None:
        self.model = model.eval() if hasattr(model, "eval") else model
        self.kb = kb
        self.mouse = mouse
        self.frame_fn = frame_fn
        self.state_fn = state_fn
        self.coord_fn = coord_fn
        self.angle_fn = angle_fn
        self.clock = clock
        self.device = device
        self._next_at = 0.0
        self._history: deque[tuple[float, float]] = deque()

    # --- 单步 ---------------------------------------------------------
    def step(self) -> Action | None:
        if self.clock() < self._next_at:
            return None
        frame = self.frame_fn()
        if frame is None:
            return None
        image = self._to_tensor(frame)
        state = self.state_fn()
        if image.dim() == 3:
            image = image.unsqueeze(0)
        if state.dim() == 1:
            state = state.unsqueeze(0)
        with torch.no_grad():
            logits, t_next, turn = self.model(image.to(self.device), state.to(self.device))
        action = Action(int(logits.argmax(dim=1).item()))
        wait = float(t_next.flatten()[0].item()) if t_next.numel() else 0.0
        self._next_at = self.clock() + max(0.0, min(wait, 2.0))
        self._dispatch(action)
        return action

    def _to_tensor(self, frame):
        if hasattr(frame, "dim"):
            return frame
        from jx3auto.features.flight.dataset import preprocess

        return preprocess(frame)

    def _dispatch(self, action: Action) -> None:
        if action == Action.SPACE:
            self.kb.press("space", SPACE_HOLD_MS)
        elif action == Action.SHIFT:
            self.kb.press("shift", SHIFT_HOLD_MS)
        elif action in (Action.TURN_LEFT, Action.TURN_RIGHT):
            deg = -30.0 if action == Action.TURN_LEFT else 30.0
            reader = self.angle_fn or (lambda: 0.0)
            self.turn_by_deg(deg, read_angle=reader)

    # --- 转向 ---------------------------------------------------------
    def turn_by_deg(self, deg: float, read_angle: Callable[[], float]) -> bool:
        """右键拖动转向；校验「确实朝目标转了」，没变化就重发，最多 TURN_ATTEMPTS 次。"""
        start = read_angle()
        for _ in range(TURN_ATTEMPTS):
            self.mouse.right_drag(dx=int(deg * 11.1), steps=20, step_ms=20)
            time.sleep(0.3)
            after = read_angle()
            moved = after - start
            # 相机转 deg 度，目标相对朝向的角度变化约 -deg
            if abs(moved) > 3.0 and abs(moved + deg) <= abs(deg) * 0.5 + 5.0:
                return True
        return False

    # --- 落地 ---------------------------------------------------------
    def is_landed(self, now: float, z: float) -> bool:
        """高度连续 LANDING_WINDOW_S 秒基本不变 → 落地。"""
        self._history.append((now, z))
        while self._history and now - self._history[0][0] > LANDING_WINDOW_S:
            self._history.popleft()
        if len(self._history) < 3 or now - self._history[0][0] < LANDING_WINDOW_S * 0.8:
            return False
        zs = [p[1] for p in self._history]
        return (max(zs) - min(zs)) < LANDING_Z_EPS
