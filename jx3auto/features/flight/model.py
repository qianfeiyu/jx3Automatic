"""飞行策略网络：画面 + 结构化状态 → 动作 / 到下次按键时间 / 转向 / 现在要不要按。"""

from __future__ import annotations

import torch
from torch import nn


class FlightNet(nn.Module):
    def __init__(self, state_dim: int = 11, hidden: int = 64) -> None:
        super().__init__()
        self.cnn = nn.Sequential(
            nn.Conv2d(3, 16, 5, stride=2, padding=2),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),
            nn.Conv2d(16, 32, 3, stride=2, padding=1),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2),
            nn.Conv2d(32, 48, 3, stride=2, padding=1),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d(1),
        )
        self.state_mlp = nn.Sequential(nn.Linear(state_dim, 32), nn.ReLU(inplace=True))
        self.trunk = nn.Sequential(nn.Linear(48 + 32, hidden), nn.ReLU(inplace=True))
        self.action_head = nn.Linear(hidden, 4)
        self.time_head = nn.Linear(hidden, 1)
        self.turn_head = nn.Linear(hidden, 2)
        # 「接下来 horizon 内要不要按」：闭环执行真正需要的就是这一个判断
        self.press_head = nn.Linear(hidden, 1)

    def forward(self, x_img: torch.Tensor, x_state: torch.Tensor):
        vision = self.cnn(x_img).flatten(1)
        state = self.state_mlp(x_state)
        feat = self.trunk(torch.cat([vision, state], dim=1))
        return (
            self.action_head(feat),
            self.time_head(feat),
            self.turn_head(feat),
            self.press_head(feat).squeeze(1),
        )
