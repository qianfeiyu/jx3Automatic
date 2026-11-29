from pathlib import Path

from jx3auto.core.config import deep_merge, load_config


def test_deep_merge_overrides_nested_keys():
    base = {"login": {"account": "a", "timeouts": {"queue_s": 120}}}
    local = {"login": {"password": "p", "timeouts": {"queue_s": 60}}}
    merged = deep_merge(base, local)
    assert merged["login"]["account"] == "a"
    assert merged["login"]["password"] == "p"
    assert merged["login"]["timeouts"]["queue_s"] == 60


def test_deep_merge_does_not_mutate_inputs():
    base = {"login": {"account": "a"}}
    local = {"login": {"account": "b"}}
    deep_merge(base, local)
    assert base["login"]["account"] == "a"
    assert local["login"]["account"] == "b"


def test_load_config_without_local_file(tmp_path: Path):
    (tmp_path / "config.yaml").write_text("login:\n  account: a\n", encoding="utf-8")
    assert load_config(tmp_path / "config.yaml")["login"]["account"] == "a"


def test_load_config_merges_local_file(tmp_path: Path):
    (tmp_path / "config.yaml").write_text("login:\n  account: a\n  password: old\n", encoding="utf-8")
    (tmp_path / "config.local.yaml").write_text("login:\n  password: new\n", encoding="utf-8")
    cfg = load_config(tmp_path / "config.yaml")
    assert cfg["login"]["password"] == "new"
    assert cfg["login"]["account"] == "a"
