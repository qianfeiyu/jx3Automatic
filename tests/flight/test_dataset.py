"""数据集：样本形状、动作标签、按集划分。"""

from __future__ import annotations

import pytest
import torch

from jx3auto.features.flight.dataset import FlightDataset, split_episodes

from .conftest import make_episode


def test_sample_shapes(tmp_path):
    ep = make_episode(
        tmp_path,
        n_frames=5,
        keys=[{"t": 0.25, "key": "space", "down": True}],
        coords=[{"x": 0, "y": 0, "z": 0, "ts": 0.0}, {"x": 30, "y": 0, "z": 5, "ts": 0.45}],
    )
    ds = FlightDataset([ep])
    assert len(ds) >= 1
    image, state, action, t_next = ds[0]
    assert image.shape == (3, 180, 320)
    assert state.shape == (11,)
    assert action == 0  # space
    assert pytest.approx(t_next, abs=0.15) == 0.25


def test_frames_after_last_event_are_dropped(tmp_path):
    coords = [{"x": i * 0.1, "y": 0, "z": 0, "ts": i * 0.1} for i in range(11)]
    ep = make_episode(
        tmp_path,
        n_frames=5,
        keys=[{"t": 0.25, "key": "space", "down": True}],
        coords=coords,
    )
    ds = FlightDataset([ep])
    # 帧时刻 0.0/0.1/0.2 有下一次按键；0.3/0.4 之后没有事件，被丢弃
    assert len(ds) == 3


def test_epoch_timestamps_are_rebased(tmp_path):
    """回归：真键/坐标是 epoch 时间，必须相对 t0 归一。"""
    coords = [{"x": 0, "y": 0, "z": 0, "ts": 1000.0 + i * 0.1} for i in range(11)]
    ep = make_episode(
        tmp_path,
        n_frames=5,
        keys=[{"t": 1000.25, "key": "space", "down": True}],
        coords=coords,
        t0=1000.0,
    )
    ds = FlightDataset([ep])
    assert len(ds) == 3
    _img, _state, action, t_next = ds[0]
    assert action == 0
    assert t_next < 1.0  # 不是 1.79e9


def test_coord_gap_skips_frames(tmp_path):
    coords = [{"x": 0, "y": 0, "z": 0, "ts": 1.0}, {"x": 9, "y": 0, "z": 0, "ts": 3.0}]
    ep = make_episode(
        tmp_path,
        n_frames=5,
        keys=[{"t": 1.05, "key": "space", "down": True}],
        coords=coords,
    )
    assert len(FlightDataset([ep])) == 0


def test_split_keeps_episodes_whole(tmp_path):
    eps = [make_episode(tmp_path / str(i), n_frames=3) for i in range(5)]
    train, val = split_episodes(eps, val_ratio=0.4, seed=0)
    assert not (set(train) & set(val))
    assert len(train) + len(val) == 5
    assert len(val) >= 1
