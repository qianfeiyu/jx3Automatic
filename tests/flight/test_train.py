"""训练循环：能跑、loss 下降。"""

from __future__ import annotations

import torch
from torch.utils.data import DataLoader

from jx3auto.features.flight.dataset import FlightDataset
from jx3auto.features.flight.model import FlightNet
from jx3auto.features.flight.train import train_one_epoch

from .conftest import make_episode


def test_train_one_epoch_reduces_loss(tmp_path):
    eps = [
        make_episode(
            tmp_path / str(i),
            n_frames=4,
            keys=[{"t": 0.15, "key": "space", "down": True}],
            coords=[{"x": i, "y": 0, "z": 0, "ts": 0.0}],
        )
        for i in range(3)
    ]
    ds = FlightDataset(eps)
    assert len(ds) > 0
    loader = DataLoader(ds, batch_size=2, shuffle=False)
    torch.manual_seed(0)
    model = FlightNet()
    opt = torch.optim.Adam(model.parameters(), lr=3e-3)
    first = train_one_epoch(model, loader, opt, device="cpu")
    assert first["loss"] > 0
    for _ in range(4):
        last = train_one_epoch(model, loader, opt, device="cpu")
    assert last["loss"] < first["loss"]
