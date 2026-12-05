from jx3auto.core import ocr


def test_find_text_contains_vs_exact(monkeypatch):
    """「确定」按钮要 exact 匹配，否则会先命中「你确定要去纯阳吗」这句问句。

    2026-12-05 神行实机：find_text('确定') 匹配到的是问句（1279,652），
    点过去点空了传送确认；exact 才能点中真按钮（1193,693）。
    """
    monkeypatch.setattr(
        ocr,
        "ocr_texts",
        lambda frame, region=None: [
            ("你确定要去纯阳吗？（目标区域存在被攻击的危险）", (1279, 652)),
            ("确定", (1193, 693)),
            ("取消", (1365, 693)),
        ],
    )
    # 包含模式：命中问句
    assert ocr.find_text(None, "确定") == (1279, 652)
    # exact 模式：命中真按钮
    assert ocr.find_text(None, "确定", exact=True) == (1193, 693)
    # 问句检测仍用包含模式
    assert ocr.find_text(None, "你确定要去") == (1279, 652)


def test_has_text_uses_contains(monkeypatch):
    monkeypatch.setattr(ocr, "ocr_texts", lambda frame, region=None: [("神行足迹", (402, 95))])
    assert ocr.has_text(None, "神行足迹") is True
    assert ocr.has_text(None, "不存在") is False
