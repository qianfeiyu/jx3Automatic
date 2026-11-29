"""高频按键采集：短按也要抓到。"""

from __future__ import annotations

import time

from jx3auto.features.flight.keys import FastKeySource, KeySource


def test_fast_source_catches_short_press():
    """模拟一次 40ms 的短按：10Hz 轮询会漏，200Hz 必须能抓到。"""
    state = {"space": False}
    source = FastKeySource(down_fn=lambda k: state.get(k, False), keys=["space"], interval=0.002)
    source.start()
    try:
        time.sleep(0.05)
        state["space"] = True
        time.sleep(0.04)
        state["space"] = False
        time.sleep(0.05)
        events = source.poll()
    finally:
        source.stop()
    downs = [e for e in events if e["down"]]
    assert len(downs) == 1
    assert downs[0]["key"] == "space"


def test_poll_drains_events():
    state = {"space": True}
    source = FastKeySource(down_fn=lambda k: state.get(k, False), keys=["space"], interval=0.002)
    source.start()
    try:
        time.sleep(0.05)
        first = source.poll()
        second = source.poll()
    finally:
        source.stop()
    assert len(first) == 1
    assert second == []  # 取过一次就清空


def test_slow_source_misses_short_press():
    """对照：老实现按帧轮询，短按确实会漏（这就是要换的原因）。"""
    state = {"space": False}
    source = KeySource(down_fn=lambda k: state.get(k, False), keys=["space"])
    source.poll()
    state["space"] = False  # 一轮之内按下又松开，轮询看不到
    events = source.poll()
    assert [e for e in events if e["down"]] == []
