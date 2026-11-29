"""自动切链的判定逻辑。"""

from __future__ import annotations

from jx3auto.features.flight.chain import ChainSplitter


def test_start_when_stage_appears():
    splitter = ChainSplitter()
    assert splitter.update(0, 0.0) == "idle"
    assert splitter.update(2, 0.1) == "start"
    assert splitter.update(2, 0.2) == "continue"
    assert splitter.count == 1


def test_end_after_gap():
    splitter = ChainSplitter(end_gap=0.8, min_duration=0.5)
    splitter.update(2, 0.0)
    splitter.update(2, 1.0)
    assert splitter.update(0, 1.2) == "continue"  # 还在宽限期内
    assert splitter.update(0, 2.0) == "end"


def test_short_chain_discarded():
    splitter = ChainSplitter(end_gap=0.3, min_duration=1.5)
    splitter.update(2, 0.0)
    splitter.update(2, 0.3)
    assert splitter.update(0, 1.0) == "idle"  # 只有 0.3 秒，当误认丢掉
    assert splitter.count == 0


def test_brief_flicker_does_not_break_chain():
    splitter = ChainSplitter(end_gap=0.8, min_duration=0.5)
    splitter.update(2, 0.0)
    assert splitter.update(0, 0.3) == "continue"  # 一闪而过
    assert splitter.update(2, 0.5) == "continue"  # 又出现，同一条
    assert splitter.count == 1


def test_two_chains_counted_separately():
    splitter = ChainSplitter(end_gap=0.3, min_duration=0.4)
    splitter.update(2, 0.0)
    splitter.update(2, 1.0)
    splitter.update(0, 1.5)  # end
    splitter.update(2, 3.0)  # start
    assert splitter.count == 2
