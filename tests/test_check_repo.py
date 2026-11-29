"""tools/check_repo.py 的纯逻辑单测（不碰 git，只测判定规则）。"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("check_repo", ROOT / "tools" / "check_repo.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_repo"] = module
    spec.loader.exec_module(module)
    return module


check_repo = _load()


def test_looks_like_secret_ignores_empty_and_placeholders():
    for value in ("", "   ", "你的密码", "your-password", "changeme", "***", "xxx", "none", "abc"):
        assert check_repo.looks_like_secret(value) is False, value


def test_looks_like_secret_accepts_real_looking_values():
    for value in ("k3y-9f2a1b7c", "ghp_aBcD1234", "596554913@qq.com-secret"):
        assert check_repo.looks_like_secret(value) is True, value


def test_never_track_flags_build_outputs():
    files = [
        ".venv/Lib/site-packages/x.py",
        "debug/runs/a.png",
        "data/flights/route_x/keys.jsonl",
        "config.local.yaml",
        "pkg/__pycache__/m.cpython-312.pyc",
        "notes.log",
    ]
    assert set(check_repo.check_never_track(files)) == set(files)


def test_never_track_allows_examples_and_normal_files():
    files = [
        "config.local.yaml.example",   # 模板要进库
        "data/quest_targets.json",     # 运行必需（不在 NEVER_TRACK 里）
        "config.yaml",
        "jx3auto/core/window.py",
        "models/compass.json",
    ]
    assert check_repo.check_never_track(files) == []
