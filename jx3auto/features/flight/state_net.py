"""状态识别：从画面判断「现在是哪一级、第几段」。

分工的依据（2026-11-11 实验）：按键时刻不是视觉问题（F1 只有 0.28，和纯计时规则一样），
但「现在处于什么状态」是纯视觉问题，而且可验证——认错了立刻知道。
所以神经网络只干这件事，时机交给 policy.py 的间隔表 + 执行器的落地校验。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
from torch import nn
from torch.utils.data import Dataset

from jx3auto.features.flight.dataset import preprocess

STAGE_NUM = 4
SEG_NUM = 7  # 0 = 未知，1~6 段


def _load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


class StateDataset(Dataset):
    """每帧 → (画面, 层级, 段位)。没有阶段标注（stage=0）的帧跳过。"""

    def __init__(self, episodes: list[Path], *, max_per_episode: int | None = None) -> None:
        self.items: list[tuple[Path, int, int]] = []
        for ep in episodes:
            ep = Path(ep)
            meta_path = ep / "meta.json"
            stages_path = ep / "stages.json"
            if not meta_path.exists() or not stages_path.exists():
                continue
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            fps = float(meta.get("fps") or 10.0)
            rows = json.loads(stages_path.read_text(encoding="utf-8"))
            frames = sorted((ep / "frames").glob("*.jpg"))
            for row in rows:
                stage = int(row.get("stage", 0))
                seg = int(row.get("seg", 0))
                if stage == 0:
                    continue
                index = int(row.get("idx", 0))
                if not (1 <= index <= len(frames)):
                    continue
                seg = min(max(seg, 0), SEG_NUM - 1)
                self.items.append((frames[index - 1], stage, seg))
                if max_per_episode and len([i for i in self.items if i[0].parent == frames[0].parent]) >= max_per_episode:
                    break

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, i: int):
        path, stage, seg = self.items[i]
        image = cv2.imread(str(path))
        if image is None:
            raise FileNotFoundError(path)
        return preprocess(image), stage, seg


class StateNet(nn.Module):
    def __init__(self, hidden: int = 64) -> None:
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
        self.trunk = nn.Sequential(nn.Linear(48, hidden), nn.ReLU(inplace=True))
        self.stage_head = nn.Linear(hidden, STAGE_NUM)
        self.seg_head = nn.Linear(hidden, SEG_NUM)

    def forward(self, x_img: torch.Tensor):
        feat = self.trunk(self.cnn(x_img).flatten(1))
        return self.stage_head(feat), self.seg_head(feat)


def _class_weights(labels: list[int], num: int) -> torch.Tensor:
    counts = [0] * num
    for label in labels:
        counts[label] += 1
    total = sum(counts) or 1
    return torch.tensor([total / (num * c) if c else 0.0 for c in counts], dtype=torch.float32)


def train_state(episodes: list[Path], out_path: Path, epochs: int = 12, batch: int = 64, device: str | None = None) -> dict:
    from torch.utils.data import DataLoader

    dataset = StateDataset(episodes)
    if len(dataset) == 0:
        raise SystemExit("没有带阶段标注的帧，先跑 flight --label-all")
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")

    stages = [item[1] for item in dataset.items]
    segs = [item[2] for item in dataset.items]
    stage_w = _class_weights(stages, STAGE_NUM).to(device)
    seg_w = _class_weights(segs, SEG_NUM).to(device)

    n_val = max(1, int(len(dataset) * 0.2))
    indices = torch.randperm(len(dataset), generator=torch.Generator().manual_seed(0)).tolist()
    val_idx, train_idx = set(indices[:n_val]), set(indices[n_val:])

    from torch.utils.data import Subset

    train_ds = Subset(dataset, sorted(train_idx))
    val_ds = Subset(dataset, sorted(val_idx))
    train_loader = DataLoader(train_ds, batch_size=batch, shuffle=True)
    val_loader = DataLoader(val_ds, batch_size=batch)

    model = StateNet().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    ce = nn.CrossEntropyLoss
    stage_loss = ce(weight=stage_w)
    seg_loss = ce(weight=seg_w)

    for epoch in range(epochs):
        model.train()
        total = seen = 0
        correct = 0
        for image, stage, seg in train_loader:
            image = image.to(device)
            stage = torch.as_tensor(stage, device=device)
            seg = torch.as_tensor(seg, device=device)
            opt.zero_grad()
            logit_stage, logit_seg = model(image)
            loss = stage_loss(logit_stage, stage) + seg_loss(logit_seg, seg)
            loss.backward()
            opt.step()
            total += float(loss) * stage.numel()
            seen += stage.numel()
            correct += int((logit_stage.argmax(1) == stage).sum())
        print(f"epoch {epoch + 1}/{epochs} loss={total / seen:.3f} stage_acc={correct / seen:.3f}")

    model.eval()
    stage_ok = seg_ok = 0
    stage_conf = torch.zeros(STAGE_NUM, STAGE_NUM, dtype=torch.long)
    with torch.no_grad():
        for image, stage, seg in val_loader:
            image = image.to(device)
            logit_stage, logit_seg = model(image)
            pred_stage = logit_stage.argmax(1).cpu()
            pred_seg = logit_seg.argmax(1).cpu()
            stage = torch.as_tensor(stage)
            seg = torch.as_tensor(seg)
            stage_ok += int((pred_stage == stage).sum())
            seg_ok += int((pred_seg == seg).sum())
            for true, pred in zip(stage.tolist(), pred_stage.tolist()):
                stage_conf[true, pred] += 1
    total_val = len(val_ds)
    report = {
        "train": len(train_ds),
        "val": total_val,
        "stage_acc": round(stage_ok / max(total_val, 1), 3),
        "seg_acc": round(seg_ok / max(total_val, 1), 3),
        "confusion": stage_conf.tolist(),
    }
    print("验证集:", report)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({"model": model.state_dict(), "input": [3, 180, 320]}, out_path)
    print("已保存", out_path)
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="训练状态识别模型")
    parser.add_argument("--data", default="data/flights")
    parser.add_argument("--out", default="models/state.pt")
    parser.add_argument("--epochs", type=int, default=12)
    args = parser.parse_args(argv)

    episodes = sorted(p for p in Path(args.data).glob("*") if (p / "frames").is_dir())
    train_state(episodes, Path(args.out), epochs=args.epochs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
