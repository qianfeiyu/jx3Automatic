import jx3auto.core.input as inp


def test_char_codes_keeps_case_and_symbols():
    assert inp.char_codes("Ab1!") == [65, 98, 49, 33]


def test_char_codes_rejects_empty():
    assert inp.char_codes("") == []


def test_post_text_posts_one_message_per_char(monkeypatch):
    sent = []
    monkeypatch.setattr(inp, "post_char", lambda hwnd, ch, delay_ms=60: sent.append((hwnd, ch)))
    inp.post_text(0x1234, "ab1", delay_ms=0)
    assert sent == [(0x1234, "a"), (0x1234, "b"), (0x1234, "1")]


def test_post_backspace_posts_keydown_count_times(monkeypatch):
    sent = []
    monkeypatch.setattr(
        inp.user32, "PostMessageW", lambda hwnd, msg, wp, lp: sent.append((msg, wp))
    )
    inp.post_backspace(0x1234, 3, delay_ms=0)
    assert sent == [(inp.WM_KEYDOWN, inp.VK_BACK)] * 3
