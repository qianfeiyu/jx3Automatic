"""标注：阶段跳变压缩、与真键对齐、单集标注产物。"""

from __future__ import annotations

import json

from jx3auto.features.flight.label import (
    align_stage_to_keys,
    collapse_stages,
    label_episode,
)


def test_collapse_keeps_only_changes():
    rows = [
        {"t": 0.0, "stage": 0, "seg": 0},
        {"t": 0.1, "stage": 0, "seg": 0},
        {"t": 0.2, "stage": 1, "seg": 1},
        {"t": 0.3, "stage": 1, "seg": 1},
        {"t": 0.4, "stage": 1, "seg": 2},
        {"t": 0.6, "stage": 1, "seg": 2},
    ]
    out = collapse_stages(rows)
    # NONE 被跳过；0.4 那个二段只停留 0.2s（<0.25）算抖动，被并回前一段
    assert [(r["t"], r["stage"], r["seg"]) for r in out] == [(0.2, 1, 1)]


def test_collapse_can_keep_none():
    rows = [{"t": 0.0, "stage": 0, "seg": 0}, {"t": 0.5, "stage": 1, "seg": 1}]
    out = collapse_stages(rows, ignore_none=False, min_hold=0)
    assert [r["stage"] for r in out] == [0, 1]


def test_align_matches_key_within_tolerance():
    transitions = [{"t": 1.0, "stage": 1, "seg": 1}, {"t": 2.0, "stage": 2, "seg": 1}]
    keys = [
        {"t": 1.05, "key": "space", "down": True},
        {"t": 2.30, "key": "shift", "down": True},
    ]
    result = align_stage_to_keys(transitions, keys, tol=0.12)
    assert len(result["matched"]) == 1
    assert result["matched"][0]["key"] == "space"
    assert result["unmatched_keys"] == 1
    assert result["stage_mismatch"] == 1


def test_align_ignores_key_up():
    transitions = [{"t": 1.0, "stage": 1, "seg": 1}]
    keys = [{"t": 1.0, "key": "space", "down": False}]
    result = align_stage_to_keys(transitions, keys, tol=0.12)
    assert result["matched"] == []


def test_label_episode_writes_relative_events(tmp_path):
    from tests.flight.conftest import make_episode

    ep = make_episode(
        tmp_path,
        n_frames=3,
        keys=[{"t": 100.5, "key": "space", "down": True}],
        coords=[{"x": 1.0, "y": 2.0, "z": 3.0, "ts": 100.1}],
        t0=100.0,
    )
    summary = label_episode(ep, reader=None)
    assert summary["keys"] == 1
    assert summary["coords"] == 1
    payload = json.loads((ep / "events.json").read_text(encoding="utf-8"))
    assert payload["keys"][0]["t"] == 0.5
    assert payload["coords"][0]["ts"] == 0.1
    assert payload["transitions"] == []


def test_label_episode_from_strips_finds_transition(tmp_path):
    """条带 + 模板 → 阶段跳变（整条链路，不依赖游戏）。"""
    import cv2
    import numpy as np

    from jx3auto.features.flight.stage import StageReader

    rng = np.random.default_rng(11)
    tpl = np.full((36, 80, 3), 20, dtype=np.uint8)
    for _ in range(8):
        y = int(rng.integers(0, 28))
        x = int(rng.integers(0, 72))
        tpl[y : y + 6, x : x + 6] = (60, 190, 250)  # BGR 金色（模板会转掩膜）
    tpl_dir = tmp_path / "tpl"
    tpl_dir.mkdir()
    cv2.imwrite(str(tpl_dir / "s1_yaoyaoyou.png"), tpl)

    ep = tmp_path / "ep"
    (ep / "frames").mkdir(parents=True)
    (ep / "strips").mkdir()
    for n in range(1, 5):
        strip = np.full((200, 900, 3), 15, dtype=np.uint8)
        if n >= 3:
            strip[60 : 60 + 36, 700 : 700 + 80] = tpl
        cv2.imwrite(str(ep / "strips" / f"{n:04d}.jpg"), strip)
        cv2.imwrite(str(ep / "frames" / f"{n:04d}.jpg"), np.zeros((180, 320, 3), dtype=np.uint8))
    (ep / "meta.json").write_text(json.dumps({"frames": 4, "fps": 10, "t0": 0.0, "invalid": False}), encoding="utf-8")
    (ep / "keys.jsonl").write_text(
        json.dumps({"t": 0.21, "key": "space", "down": True}) + "\n", encoding="utf-8"
    )

    reader = StageReader(tpl_dir, region=(0, 200), allow_ocr=False)
    summary = label_episode(ep, reader)
    # 前两帧没有阶段字（STAGE_NONE 被跳过），只有后两帧是 s1
    assert summary["stage_transitions"] == 1
    payload = json.loads((ep / "events.json").read_text(encoding="utf-8"))
    assert [t["stage"] for t in payload["transitions"]] == [1]
    assert payload["transitions"][0]["t"] == 0.2
    assert summary["stage_alignment"]["matched"][0]["key"] == "space"
