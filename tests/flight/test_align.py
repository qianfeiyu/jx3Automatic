"""闭环转向：速率自校正 + 收敛性。"""

from __future__ import annotations

import math

from jx3auto.features.flight.align import (
    MAX_STEP_DEG,
    MIN_HOLD_MS,
    RATE_MAX,
    RATE_MIN,
    TOL_DEG,
    Turner,
    align_bearing,
    normalize,
)


class FakeKeys:
    """假的按键服务：按毫秒 × 速率改朝向。"""

    def __init__(self, heading: float, rate: float = 260.0) -> None:
        self.heading = heading
        self.rate = rate
        self.sent: list[tuple[str, int]] = []
        self.deaf = False

    def press(self, key: str, hold_ms: int = 50) -> None:
        self.sent.append((key, hold_ms))
        if self.deaf:
            return
        sign = 1.0 if key == "]" else -1.0
        self.heading = (self.heading + sign * self.rate * hold_ms / 1000.0) % 360.0

    def read(self) -> float:
        return self.heading


def test_normalize_wraps():
    assert normalize(370.0) == 10.0
    assert normalize(-190.0) == 170.0
    assert normalize(180.0) == -180.0


def test_turner_picks_key_and_clamps_step():
    turner = Turner(rate=200.0)
    key, hold = turner.command(2.0)
    assert key == "]"
    assert hold == MIN_HOLD_MS          # 2 度只要 10ms，短到游戏不认，按最小值
    key, hold = turner.command(20.0)
    assert key == "]"
    assert 90 <= hold <= 110            # 20 度 / 200 度每秒 = 100ms
    key, hold = turner.command(-5.0)
    assert key == "["
    # 单步上限：不管差多少度，按住时间不超过 MAX_STEP_DEG/rate
    _key, big = turner.command(179.0)
    assert big <= round(MAX_STEP_DEG / 200.0 * 1000) + 1
    _key, tiny = turner.command(0.2)
    assert tiny == MIN_HOLD_MS


def test_turner_learns_actual_rate():
    turner = Turner(rate=200.0)
    turner.learn("]", 100, 30.0)   # 300 度/秒 → 200 和 300 的平均
    assert 240.0 <= turner.rate["]"] <= 260.0
    turner.learn("[", 100, 30.0)
    assert turner.rate["["] != 200.0
    # 离谱的实测值（读错帧）不能污染估计
    before = turner.rate["]"]
    turner.learn("]", 100, 5000.0)
    assert turner.rate["]"] == before
    turner.learn("]", 100, 1.0)    # 低于 RATE_MIN
    assert RATE_MIN <= turner.rate["]"] <= RATE_MAX


def test_align_converges_when_rate_guess_is_wrong():
    keys = FakeKeys(heading=0.0, rate=260.0)   # 比默认 200 快 30%
    ok, diff, history = align_bearing(140.0, keys.read, keys, log=lambda _m: None, settle=0.0)
    assert ok, history
    assert diff is not None and abs(diff) <= TOL_DEG
    assert len(history) <= 10


def test_align_converges_for_negative_bearing():
    keys = FakeKeys(heading=30.0, rate=150.0)
    ok, diff, _history = align_bearing(-100.0, keys.read, keys, log=lambda _m: None, settle=0.0)
    assert ok
    assert diff is not None and abs(diff) <= TOL_DEG


def test_align_stops_immediately_when_already_pointed():
    keys = FakeKeys(heading=90.0)
    ok, diff, history = align_bearing(93.0, keys.read, keys, log=lambda _m: None, settle=0.0)
    assert ok and diff is not None and abs(diff) <= TOL_DEG
    assert history == []
    assert keys.sent == []


def test_align_gives_up_when_keys_have_no_effect():
    keys = FakeKeys(heading=0.0)
    keys.deaf = True
    ok, _diff, _history = align_bearing(120.0, keys.read, keys, log=lambda _m: None, settle=0.0)
    assert not ok
    assert len(keys.sent) == 2     # 连两步没动就停，不空转 10 次


def test_align_survives_missing_heading():
    keys = FakeKeys(heading=0.0)
    readings = iter([None, None, 0.0, 5.0])

    def flaky() -> float | None:
        return next(readings, 5.0)

    ok, diff, _history = align_bearing(0.0, flaky, keys, log=lambda _m: None, settle=0.0)
    assert ok
    assert diff is not None and abs(diff) <= TOL_DEG


def test_align_tolerates_180_degree_ambiguity_free_turn():
    # 起点正好背对目标：必须走过去而不是原地判断「已对齐」
    keys = FakeKeys(heading=0.0, rate=200.0)
    ok, diff, _history = align_bearing(180.0, keys.read, keys, log=lambda _m: None, settle=0.0)
    assert ok
    assert diff is not None and abs(diff) <= TOL_DEG
    assert math.isfinite(diff)


class FakeKeysDrag(FakeKeys):
    """会拖鼠标的假按键服务：turn(像素) 按 度/像素 改朝向。"""

    def __init__(self, heading: float, rate: float = 200.0, deg_per_pixel: float = 0.075) -> None:
        super().__init__(heading=heading, rate=rate)
        self.deg_per_pixel = deg_per_pixel
        self.drags: list[int] = []
        self.drag_deaf = False

    def turn(self, pixels: int) -> None:
        self.drags.append(pixels)
        if self.drag_deaf:
            return
        self.heading = (self.heading + pixels * self.deg_per_pixel) % 360.0


def test_fine_stage_uses_drag_inside_window():
    """误差 15° 以内应改用拖动，而且能收到容差以内。"""
    keys = FakeKeysDrag(heading=0.0, deg_per_pixel=0.075)
    ok, diff, history = align_bearing(
        9.0, keys.read, keys, tol=2.0, rounds=10, log=lambda _m: None, settle=0.0
    )
    assert ok, history
    assert diff is not None and abs(diff) <= 2.0
    assert keys.drags, "应当走拖动档"
    assert all("drag" in row for row in history)


def test_fine_stage_learns_drag_gain():
    """拖动增益与默认值差一倍时，靠自校正也要收敛。"""
    keys = FakeKeysDrag(heading=0.0, deg_per_pixel=0.035)   # 比默认慢一倍多
    ok, diff, _history = align_bearing(
        12.0, keys.read, keys, tol=2.0, rounds=12, log=lambda _m: None, settle=0.0
    )
    assert ok
    assert diff is not None and abs(diff) <= 2.0


def test_fine_stage_falls_back_when_drag_does_nothing():
    """拖动完全不生效时要退回键盘档，而不是白拖十次。"""
    keys = FakeKeysDrag(heading=0.0, rate=200.0)
    keys.drag_deaf = True
    ok, diff, history = align_bearing(
        6.0, keys.read, keys, tol=2.0, rounds=10, log=lambda _m: None, settle=0.0
    )
    assert any("key" in row for row in history), "应当退回键盘档"
    assert ok or (diff is not None)


def test_coarse_stage_still_used_for_big_errors():
    # 故意让角色转得比估计快（320 度/秒 vs 默认 200），大步骤会冲过头，
    # 冲进 15 度窗口后就应该交给拖动收尾
    keys = FakeKeysDrag(heading=0.0, rate=320.0)
    ok, diff, history = align_bearing(
        120.0, keys.read, keys, tol=2.0, rounds=12, log=lambda _m: None, settle=0.0
    )
    assert ok
    assert any("key" in row for row in history), "大角度应先用键盘"
    assert keys.drags, "最后几度应交给拖动"
