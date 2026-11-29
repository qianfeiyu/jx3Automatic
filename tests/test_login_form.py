import numpy as np

import jx3auto.features.login.loginform as lf


class _FakeSession:
    def __init__(self):
        self.clicks = []
        self.info = type("Info", (), {"hwnd": 1})()

    def click_client(self, x, y):
        self.clicks.append((x, y))

    def grab(self):
        return np.zeros((10, 10, 3), np.uint8)


def test_password_ok_true_when_dot_count_matches(monkeypatch):
    monkeypatch.setattr(lf, "count_dots", lambda frame, box: 8)
    cfg = {"password_field": [1, 2, 3, 4]}
    assert lf.password_ok(np.zeros((10, 10, 3), np.uint8), cfg, 8) is True


def test_password_ok_false_when_count_differs(monkeypatch):
    monkeypatch.setattr(lf, "count_dots", lambda frame, box: 7)
    cfg = {"password_field": [1, 2, 3, 4]}
    assert lf.password_ok(np.zeros((10, 10, 3), np.uint8), cfg, 8) is False


def test_fill_clears_before_typing(monkeypatch):
    order = []
    monkeypatch.setattr(lf, "post_backspace", lambda hwnd, count, delay_ms=40: order.append("clear"))
    monkeypatch.setattr(lf, "post_text", lambda hwnd, text, delay_ms=60: order.append("type"))
    monkeypatch.setattr(lf, "password_ok", lambda frame, cfg, want: True)
    session = _FakeSession()
    ok = lf.fill_password(session, None, {"password_field": [1, 2, 3, 4], "password": "pw"})
    assert order == ["clear", "type"]
    assert ok is True
    assert session.clicks == [(2, 4)]
