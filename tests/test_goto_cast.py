"""读条进度检测（2026-12-26 读碑读条被走位打断）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("goto_point", ROOT / "tools" / "goto_point.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["goto_point"] = module
    spec.loader.exec_module(module)
    return module


goto_point = _load()


def test_is_cast_bar_matches_progress_texts():
    assert goto_point.is_cast_bar("积雪 (1.25/3.00)")
    assert goto_point.is_cast_bar("参悟 0.0/60.00")
    assert goto_point.is_cast_bar("0/10.00")
    assert goto_point.is_cast_bar("话162/60.00")


def test_is_cast_bar_ignores_plain_fractions_and_text():
    assert not goto_point.is_cast_bar("1/5")
    assert not goto_point.is_cast_bar("2820/2820")
    assert not goto_point.is_cast_bar("柒柒【F】")
    assert not goto_point.is_cast_bar("")
    assert not goto_point.is_cast_bar(None)
