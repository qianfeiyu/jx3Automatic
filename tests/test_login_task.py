import numpy as np

import jx3auto.features.login.task as task
from jx3auto.core.run import TaskResult


class _FakeLoop:
    def __init__(self, **flags):
        self._decision = None
        if flags.get("queue_wait"):
            from jx3auto.features.login.decide import Decision

            self._decision = Decision("queue_wait", "超过预算")
        elif flags.get("done"):
            from jx3auto.features.login.decide import Decision

            self._decision = Decision("done")
        self.stage = "start"
        self.clicked_login = False
        self.session = type("S", (), {"grab": lambda self: np.zeros((4, 4, 3), np.uint8)})()

    def step(self):
        return self._decision

    def close(self):
        return None


def test_queue_wait_message_prefix(monkeypatch):
    monkeypatch.setattr(task, "LoginLoop", lambda **kw: _FakeLoop(queue_wait=True))
    res = task.run({"login": {"account": "a", "password": "p", "character": "示例角色"}}, dry_run=True)
    assert isinstance(res, TaskResult) and res.message.startswith("排队中")


def test_already_in_game_message(monkeypatch):
    monkeypatch.setattr(task, "LoginLoop", lambda **kw: _FakeLoop(done=True))
    res = task.run({"login": {"account": "a", "password": "p"}}, dry_run=True)
    assert res.ok and res.message == "已经在游戏里"


def test_client_size_mismatch_is_reported():
    assert task.client_size_ok((1920, 1080), (2560, 1351)) is False
    assert task.client_size_ok((2560, 1351), (2560, 1351)) is True


def test_observation_picks_up_error_text(monkeypatch):
    monkeypatch.setattr(task, "match_error", lambda frame, cfg: "maintenance")
    assert task.observe_errors(None, {"login": {}}) == "maintenance"


def test_queue_elapsed_basic():
    assert task.queue_elapsed(1000.0, 880.0) == 120.0
    assert task.queue_elapsed(100.0, 200.0) == 0.0
    assert task.queue_elapsed(100.0, None) == 0.0
