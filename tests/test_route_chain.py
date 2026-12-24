"""tools/route_chain.py 的纯逻辑单测（不跑回放）。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("route_chain", ROOT / "tools" / "route_chain.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["route_chain"] = module
    spec.loader.exec_module(module)
    return module


route_chain = _load()


@pytest.fixture()
def chains_dir(tmp_path, monkeypatch):
    """把链目录指到临时目录，并在其中伪造一条存在的路线。"""
    routes = tmp_path / "flights"
    (routes / "route_demo").mkdir(parents=True)
    chains = tmp_path / "chains"
    chains.mkdir()
    monkeypatch.setattr(route_chain, "CHAINS", chains)
    monkeypatch.setattr(route_chain, "ROUTES", routes)
    return chains


def test_load_chain_ok(chains_dir):
    (chains_dir / "demo.json").write_text(
        json.dumps({"name": "演示", "steps": [{"route": "route_demo", "walk_target": "某点"}]}),
        encoding="utf-8",
    )
    chain = route_chain.load_chain("demo")
    assert chain["name"] == "演示"
    assert chain["steps"][0]["route"] == "route_demo"


def test_load_chain_rejects_missing_route(chains_dir):
    (chains_dir / "bad.json").write_text(
        json.dumps({"steps": [{"route": "route_不存在"}]}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="路线不存在"):
        route_chain.load_chain("bad")


def test_load_chain_rejects_empty_steps(chains_dir):
    (chains_dir / "empty.json").write_text(json.dumps({"steps": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="没有任何步骤"):
        route_chain.load_chain("empty")


def test_load_chain_missing_file(chains_dir):
    with pytest.raises(FileNotFoundError):
        route_chain.load_chain("nope")


def test_describe_shows_steps_and_wait(chains_dir):
    chain = {
        "name": "两步",
        "steps": [
            {"route": "route_demo", "walk_target": "A", "wait_s": 11},
            {"route": "route_demo"},
        ],
    }
    text = route_chain.describe(chain)
    assert "两步" in text and "等 11s" in text and "不走动" in text


def test_describe_shows_wait_complete(chains_dir):
    chain = {"name": "等完成", "steps": [{"route": "route_demo", "wait_complete": 45}]}
    assert "等完成≤45s" in route_chain.describe(chain)


def test_list_chains_reads_directory(chains_dir):
    (chains_dir / "a.json").write_text("{}", encoding="utf-8")
    (chains_dir / "b.json").write_text("{}", encoding="utf-8")
    assert route_chain.list_chains() == ["a", "b"]
