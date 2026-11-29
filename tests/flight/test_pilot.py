"""执行器：动作下发、转向校验重发、落地判定。"""

from __future__ import annotations

import torch

from jx3auto.features.flight.dataset import Action
from jx3auto.features.flight.pilot import Pilot


class FakeKB:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int | None]] = []

    def press(self, key: str, hold_ms: int = 0) -> None:
        self.calls.append((key, hold_ms))

    def hold(self, key: str, ms: int) -> None:
        self.calls.append((key, ms))


class FakeMouse:
    def __init__(self, works: bool = True) -> None:
        self.works = works
        self.drags: list[int] = []

    def right_drag(self, dx: int = 0, dy: int = 0, steps: int = 20, step_ms: int = 20) -> None:
        self.drags.append(dx)


class ScriptedModel(torch.nn.Module):
    def __init__(self, actions: list[int], turns: list[int] | None = None) -> None:
        super().__init__()
        self.actions = actions
        self.turns = turns or [0] * len(actions)
        self.i = 0

    def forward(self, image, state):
        idx = min(self.i, len(self.actions) - 1)
        self.i += 1
        logits = torch.zeros(1, 4)
        logits[0, self.actions[idx]] = 10.0
        turn = torch.zeros(1, 2)
        turn[0, self.turns[idx]] = 10.0
        return logits, torch.zeros(1, 1), turn


def test_step_dispatches_space_and_shift():
    kb = FakeKB()
    pilot = Pilot(
        model=ScriptedModel([Action.SPACE, Action.SHIFT]),
        kb=kb,
        mouse=FakeMouse(),
        frame_fn=lambda: torch.zeros(3, 180, 320),
        state_fn=lambda: torch.zeros(8),
        coord_fn=lambda: None,
    )
    pilot.step()
    pilot.step()
    assert kb.calls[0] == ("space", 150)
    assert kb.calls[1] == ("shift", 150)


def test_turn_retries_then_fails():
    mouse = FakeMouse(works=False)
    pilot = Pilot(
        model=ScriptedModel([Action.TURN_LEFT]),
        kb=FakeKB(),
        mouse=mouse,
        frame_fn=lambda: torch.zeros(3, 180, 320),
        state_fn=lambda: torch.zeros(8),
        coord_fn=lambda: None,
    )
    assert pilot.turn_by_deg(-30, read_angle=lambda: -30.0) is False
    assert len(mouse.drags) == 3


def test_turn_succeeds_after_first_drag():
    mouse = FakeMouse(works=True)
    angles = iter([-30.0, -5.0, -2.0])
    pilot = Pilot(
        model=ScriptedModel([Action.TURN_LEFT]),
        kb=FakeKB(),
        mouse=mouse,
        frame_fn=lambda: torch.zeros(3, 180, 320),
        state_fn=lambda: torch.zeros(8),
        coord_fn=lambda: None,
    )
    assert pilot.turn_by_deg(-30, read_angle=lambda: next(angles)) is True
    assert len(mouse.drags) == 1


def test_landing_detected_when_z_stable():
    pilot = Pilot(
        model=ScriptedModel([Action.SPACE]),
        kb=FakeKB(),
        mouse=FakeMouse(),
        frame_fn=lambda: torch.zeros(3, 180, 320),
        state_fn=lambda: torch.zeros(8),
        coord_fn=lambda: None,
    )
    assert pilot.is_landed(0.0, 10.0) is False
    assert pilot.is_landed(0.1, 10.0) is False
    assert pilot.is_landed(0.2, 10.1) is False  # 窗口还没满
    assert pilot.is_landed(0.4, 10.05) is True   # 0.4s 内 z 稳定
    assert pilot.is_landed(0.5, 30.0) is False   # 突然拔高，不算落地


class TimedModel(torch.nn.Module):
    def __init__(self, wait: float) -> None:
        super().__init__()
        self.wait = wait

    def forward(self, image, state):
        logits = torch.zeros(1, 4)
        logits[0, 0] = 10.0
        return logits, torch.tensor([[self.wait]]), torch.zeros(1, 2)


def test_step_waits_for_predicted_time():
    now = [0.0]
    kb = FakeKB()
    pilot = Pilot(
        model=TimedModel(wait=0.5),
        kb=kb,
        mouse=FakeMouse(),
        frame_fn=lambda: torch.zeros(3, 180, 320),
        state_fn=lambda: torch.zeros(8),
        coord_fn=lambda: None,
        clock=lambda: now[0],
    )
    assert pilot.step() is not None
    assert len(kb.calls) == 1
    now[0] = 0.3
    assert pilot.step() is None  # 还没到期，不按
    assert len(kb.calls) == 1
    now[0] = 0.6
    assert pilot.step() is not None
    assert len(kb.calls) == 2


def test_step_accepts_numpy_frame():
    import numpy as np

    kb = FakeKB()
    pilot = Pilot(
        model=ScriptedModel([Action.SPACE]),
        kb=kb,
        mouse=FakeMouse(),
        frame_fn=lambda: np.zeros((180, 320, 3), dtype=np.uint8),
        state_fn=lambda: torch.zeros(8),
        coord_fn=lambda: None,
    )
    assert pilot.step() is not None
    assert kb.calls == [("space", 150)]
