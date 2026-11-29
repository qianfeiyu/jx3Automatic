"""二级（鹤意）平飞维持与降落的规则测试。

规则来自实飞：平飞别按空格、掉出去才补、降落走 T4→Shift→T5、绝不能松 W。
"""

from __future__ import annotations

from jx3auto.features.flight.cruise import LANDED_GAP, RECOVER_GAP, SHIFT_GAP, Tier2Pilot


class FakeKeys:
    def __init__(self) -> None:
        self.sent: list[tuple[str, int]] = []

    def press(self, key: str, hold_ms: int = 50) -> None:
        self.sent.append((key, hold_ms))

    def key_up(self, key: str = "w") -> None:  # noqa: ARG002 - 只为接口对齐
        self.sent.append((f"up:{key}", 0))


def make():
    keys = FakeKeys()
    pilot = Tier2Pilot(keys, log=lambda _m: None)
    return keys, pilot


def test_plane_holds_still():
    """二级 T3 平飞：一个键都不该按。"""
    keys, pilot = make()
    for tick in range(10):
        assert pilot.cruise(2, 3, now=tick * 0.1) == "plane"
    assert keys.sent == []


def test_recover_presses_space_when_leaving_plane():
    keys, pilot = make()
    assert pilot.cruise(2, 4, now=1.0) == "recover"
    assert keys.sent == [("space", 40)]
    # 节流：0.6 秒内不重复按
    assert pilot.cruise(2, 5, now=1.2) == "recover"
    assert keys.sent == [("space", 40)]
    assert pilot.cruise(2, 5, now=1.0 + RECOVER_GAP + 0.01) == "recover"
    assert len(keys.sent) == 2


def test_climb_from_tier1_presses_space_then_shift_at_five():
    keys, pilot = make()
    assert pilot.cruise(1, 2, now=0.0) == "climb"
    assert keys.sent == [("space", 40)]
    assert pilot.cruise(1, 5, now=2.0) == "climb"
    assert ("shift", 40) in keys.sent
    # Shift 也有节流
    before = len(keys.sent)
    pilot.cruise(1, 5, now=2.0 + SHIFT_GAP * 0.5)
    assert len(keys.sent) == before


def test_stage_zero_and_unknown_stages_just_wait():
    """stage 0（没段位）和 stage 3（疾跑纵跃）都不许被判成落地。

    2026-11-24 首飞两次撞山都是这个原因：把起手阶段的 stage 3 当「不在轻功里」，
    直接松 W，人还没爬起来就掉下去了。
    """
    keys, pilot = make()
    assert pilot.cruise(0, 0, now=0.0) == "wait"
    assert pilot.cruise(3, 2, now=0.5) == "wait"
    assert keys.sent == [], "过渡阶段一个键都不该按"
    assert pilot.descend(0, 0, now=0.0) == "landed"


def test_descend_t4_shifts_to_t5():
    keys, pilot = make()
    assert pilot.descend(2, 4, now=5.0) == "working"
    assert keys.sent == [("shift", 40)]


def test_descend_t5_does_not_touch_w():
    """T5 大幅降落是自动的，只要保持 W——不能松，也不能乱按。"""
    keys, pilot = make()
    for tick in range(8):
        assert pilot.descend(2, 5, now=10.0 + tick * 0.2) == "working"
    assert keys.sent == []


def test_descend_from_plane_pushes_toward_t4():
    keys, pilot = make()
    assert pilot.descend(2, 3, now=20.0) == "working"
    assert keys.sent == [("space", 40)]


def test_descend_from_tier1_shifts_when_high_enough():
    keys, pilot = make()
    assert pilot.descend(1, 4, now=30.0) == "working"
    assert keys.sent == [("shift", 40)]
    keys2, pilot2 = make()
    assert pilot2.descend(1, 1, now=30.0) == "working"
    assert keys2.sent == [("space", 40)]


def test_never_releases_w_during_descent():
    """降落全过程不该出现松 W（那等于退出轻功，人直接掉下去）。"""
    keys, pilot = make()
    for stage, seg in [(2, 3), (2, 4), (2, 5), (2, 5), (2, 5)]:
        pilot.descend(stage, seg, now=100.0 + seg)
    assert not any(entry[0].startswith("up:") for entry in keys.sent)


def test_landed_gap_constant_is_reasonable():
    assert 0.5 <= LANDED_GAP <= 3.0


def test_unknown_segment_does_not_press():
    """段号读成 0 时不许瞎按（会把节奏打乱，实测连按 34 次空格）。"""
    keys, pilot = make()
    assert pilot.cruise(1, 0, now=1.0) == "wait"
    assert pilot.cruise(2, 0, now=2.0) == "wait"
    assert keys.sent == []


def test_observe_debounces_noisy_readings():
    """段号 OCR 会 1-3 / 1-0 / 1-4 乱跳，连续两帧一致才采信。"""
    _keys, pilot = make()
    assert pilot.observe(1, 3) == (1, 3)    # 第一帧：还没有可信值，先按它来
    assert pilot.observe(1, 3) == (1, 3)    # 第二帧一致 → 确认
    assert pilot.observe(1, 0) == (1, 3)    # 单帧抖动 → 不采信
    assert pilot.observe(1, 0) == (1, 0)    # 连续两帧 → 换掉
    assert pilot.observe(2, 0) == (1, 0)    # 又跳一格，仍沿用


def test_update_dispatches_cruise_and_descend():
    keys, pilot = make()
    # 平飞：确认两帧后进入 plane，不按键
    pilot.update(2, 3, now=1.0)
    assert pilot.update(2, 3, now=1.1) == "plane"
    assert keys.sent == []
    # 降落模式：去抖要两帧才认到 T4，之后按 Shift 进 T5
    pilot.update(2, 4, now=5.0, descending=True)
    pilot.update(2, 4, now=5.4, descending=True)
    assert ("shift", 40) in keys.sent
