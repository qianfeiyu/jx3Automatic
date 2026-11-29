"""模型：输出形状与可学习性。"""

from __future__ import annotations

import torch

from jx3auto.features.flight.model import FlightNet


def test_output_shapes():
    model = FlightNet()
    logits_action, t_next, logits_turn, logits_press = model(
        torch.zeros(2, 3, 180, 320), torch.zeros(2, 11)
    )
    assert logits_action.shape == (2, 4)
    assert t_next.shape == (2, 1)
    assert logits_turn.shape == (2, 2)
    assert logits_press.shape == (2,)


def test_can_overfit_small_batch():
    torch.manual_seed(0)
    model = FlightNet()
    x_img = torch.rand(8, 3, 180, 320)
    x_state = torch.rand(8, 11)
    y_action = torch.randint(0, 4, (8,))
    y_time = torch.rand(8, 1)
    y_turn = torch.randint(0, 2, (8,))
    y_press = torch.randint(0, 2, (8,)).float()
    opt = torch.optim.Adam(model.parameters(), lr=3e-3)
    ce = torch.nn.CrossEntropyLoss()
    mse = torch.nn.MSELoss()
    bce = torch.nn.BCEWithLogitsLoss()
    losses = []
    for _ in range(150):
        opt.zero_grad()
        a, t, tr, pr = model(x_img, x_state)
        loss = ce(a, y_action) + mse(t, y_time) + ce(tr, y_turn) + bce(pr, y_press)
        loss.backward()
        opt.step()
        losses.append(float(loss))
    assert losses[-1] < losses[0] * 0.5
