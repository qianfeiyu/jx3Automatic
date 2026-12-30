"""右侧交互列表选人的纯逻辑单测（2026-12-23 画符任务误交互到山木）。"""

from __future__ import annotations

from jx3auto.features.nav import interact


class FakeKeys:
    def __init__(self):
        self.actions = []

    def key_down(self, key):
        self.actions.append(("down", key))

    def key_up(self, key):
        self.actions.append(("up", key))

    def press(self, key, hold_ms=80):
        self.actions.append(("press", key))


def test_clean_name_strips_f_mark():
    assert interact.clean_name("山木【F】") == "山木"
    assert interact.clean_name("山木[F]") == "山木"
    assert interact.clean_name("柒柒") == "柒柒"


def test_names_match_tolerates_ocr_dropped_char():
    assert interact.names_match("柒柒", "柒柒")
    assert interact.names_match("柒柒", "柒")          # 2026-12-28 实测只读出一个柒
    assert interact.names_match("柒柒", "柒柒柒")
    assert not interact.names_match("柒柒", "山木")
    assert not interact.names_match("柒柒", None)
    assert not interact.names_match("柒柒", "")


def test_parse_entries_filters_and_sorts():
    rows = [
        ("山木【F】", (1734, 684)),
        ("柒柒", (1713, 727)),
        ("于睿", (1714, 770)),
        ("目标/焦点列表", (1770, 700)),   # 界面标题，不是交互项
        ("毛目标/焦点列表", (1770, 690)),
        ("化解", (1640, 655)),      # 左边界外
        ("87.7", (1991, 657)),      # 区域外且是数字
        ("很长很长很长很长的文字", (1714, 800)),
    ]
    entries = interact.parse_entries(rows)
    assert [name for name, _ in entries] == ["山木", "柒柒", "于睿"]


def test_f_target_prefers_f_mark(monkeypatch):
    rows = [("柒柒", (1713, 727)), ("山木【F】", (1734, 684))]
    monkeypatch.setattr(interact, "ocr_texts", lambda frame, region: rows)
    assert interact.f_target(object()) == "山木"


def test_f_target_falls_back_to_first(monkeypatch):
    rows = [("柒柒", (1713, 727)), ("于睿", (1714, 770))]
    monkeypatch.setattr(interact, "ocr_texts", lambda frame, region: rows)
    assert interact.f_target(object()) == "柒柒"


def test_ensure_target_already_first(monkeypatch):
    rows = [("柒柒【F】", (1713, 727)), ("于睿", (1714, 770))]
    monkeypatch.setattr(interact, "ocr_texts", lambda frame, region: rows)
    keys = FakeKeys()
    assert interact.ensure_interact_target(lambda: object(), keys, "柒柒") is True
    assert keys.actions == []


def test_ensure_target_accepts_dropped_char_ocr(monkeypatch):
    rows = [("柒【F】", (1713, 727)), ("于睿", (1714, 770))]
    monkeypatch.setattr(interact, "ocr_texts", lambda frame, region: rows)
    keys = FakeKeys()
    assert interact.ensure_interact_target(lambda: object(), keys, "柒柒") is True
    assert keys.actions == []


def test_ensure_target_steps_toward_then_succeeds(monkeypatch):
    frames = [
        [("山木【F】", (1734, 684)), ("柒柒", (1713, 727))],
        [("柒柒【F】", (1700, 690)), ("山木", (1734, 730))],
    ]
    seq = iter(frames)

    def ocr(frame, region):
        return next(seq, frames[-1])

    monkeypatch.setattr(interact, "ocr_texts", ocr)
    keys = FakeKeys()
    stepped = []

    def toward():
        stepped.append(1)

    assert interact.ensure_interact_target(
        lambda: object(), keys, "柒柒", toward=toward
    ) is True
    assert stepped == [1]
    assert keys.actions == []   # 没有盲按方向键


def test_ensure_target_without_toward_does_not_walk(monkeypatch):
    rows = [("山木【F】", (1734, 684)), ("柒柒", (1713, 727))]
    monkeypatch.setattr(interact, "ocr_texts", lambda frame, region: rows)
    keys = FakeKeys()
    assert interact.ensure_interact_target(lambda: object(), keys, "柒柒") is False
    assert keys.actions == []


def test_ensure_target_no_list_nudges_instead_of_esc(monkeypatch):
    # 2026-12-30：交任务时列表暂时看不到，旧逻辑 ESC→系统菜单→ESC 循环 8 次
    seq = iter([[], [], [("柒柒【F】", (1713, 727))]])

    def ocr(frame, region):
        return next(seq, [("柒柒【F】", (1713, 727))])

    monkeypatch.setattr(interact, "ocr_texts", ocr)
    keys = FakeKeys()
    stepped = []

    def toward():
        stepped.append(1)

    assert interact.ensure_interact_target(
        lambda: object(), keys, "柒柒", toward=toward
    ) is True
    assert stepped == [1]
    assert ("press", "esc") not in keys.actions


def test_ensure_target_no_list_without_toward_does_not_press_esc(monkeypatch):
    monkeypatch.setattr(interact, "ocr_texts", lambda frame, region: [])
    keys = FakeKeys()
    assert interact.ensure_interact_target(lambda: object(), keys, "柒柒") is False
    assert keys.actions == []
