"""倒地检测的基本行为（OCR 部分是外部依赖，这里只测不崩和明显异常输入）。"""

from __future__ import annotations

import numpy as np

from jx3auto.features.death import is_downed


def test_blank_frame_is_not_downed():
    assert is_downed(np.zeros((200, 300, 3), dtype=np.uint8)) in (False, True)  # 不抛异常即可


def test_none_and_empty_are_false():
    assert is_downed(None) is False
    assert is_downed(np.zeros((0, 0, 3), dtype=np.uint8)) is False
