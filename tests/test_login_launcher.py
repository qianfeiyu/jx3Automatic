from jx3auto.features.login import launcher


def test_state_ready_when_start_button_matches(monkeypatch):
    monkeypatch.setattr(launcher, "best_match", lambda frame, tpl, thr: object())
    assert launcher.launcher_state(None, {"start_button": "S", "updating": "U"}, 0.85) == "ready"


def test_state_updating_when_only_updating_matches(monkeypatch):
    monkeypatch.setattr(
        launcher, "best_match", lambda frame, tpl, thr: object() if tpl == "U" else None
    )
    assert launcher.launcher_state(None, {"start_button": "S", "updating": "U"}, 0.85) == "updating"


def test_state_unknown_when_nothing_matches(monkeypatch):
    monkeypatch.setattr(launcher, "best_match", lambda frame, tpl, thr: None)
    assert launcher.launcher_state(None, {"start_button": "S", "updating": "U"}, 0.85) == "unknown"


def test_show_window_shows_hidden_launcher(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher.win32gui, "IsWindowVisible", lambda hwnd: False)
    monkeypatch.setattr(launcher.win32gui, "IsIconic", lambda hwnd: False)
    monkeypatch.setattr(launcher.win32gui, "ShowWindow", lambda hwnd, cmd: calls.append(cmd))
    launcher.show_window(0x1234)
    assert calls == [launcher.SW_SHOW]
