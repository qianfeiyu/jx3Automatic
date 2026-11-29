"""按键源：把按键状态变化变成 down/up 事件。"""

from __future__ import annotations

from jx3auto.features.flight.keys import KeySource


def test_transitions_emit_down_and_up():
    state = {"space": False, "w": False}
    src = KeySource(down_fn=lambda key: state[key], keys=["space", "w"])
    src.poll(t=0.0)
    state["space"] = True
    ev1 = src.poll(t=0.1)
    state["w"] = True
    ev2 = src.poll(t=0.2)
    state["space"] = False
    ev3 = src.poll(t=0.3)
    assert [(e["key"], e["down"]) for e in ev1] == [("space", True)]
    assert [(e["key"], e["down"]) for e in ev2] == [("w", True)]
    assert [(e["key"], e["down"]) for e in ev3] == [("space", False)]


def test_no_change_emits_nothing():
    state = {"space": False}
    src = KeySource(down_fn=lambda key: state[key], keys=["space"])
    src.poll(t=0.0)
    assert src.poll(t=0.1) == []
