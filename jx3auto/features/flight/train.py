"""训练：动作分类 + 到下次按键时间回归 + 转向分类 + 「现在要不要按」二分类。"""

from __future__ import annotations

from typing import Iterable

import torch
from torch import nn

# 二分类的判定窗口：接下来 0.15 秒内会有一次按键就算正样本
PRESS_HORIZON = 0.15


def class_weights(dataset, num_classes: int = 4) -> torch.Tensor:
    """按键极不均衡（空格远多于 Shift），直接交叉熵会退化成「永远按空格」。"""
    counts = [0] * num_classes
    for sample in dataset.samples:
        action = int(sample[2])
        if 0 <= action < num_classes:
            counts[action] += 1
    total = sum(counts) or 1
    weights = [total / (num_classes * count) if count else 0.0 for count in counts]
    return torch.tensor(weights, dtype=torch.float32)


def press_pos_weight(loader: Iterable, horizon: float = PRESS_HORIZON) -> float:
    """负样本/正样本比例，作为 BCE 的 pos_weight。"""
    pos = neg = 0
    for _img, _state, _action, t_next in loader:
        t_next = torch.as_tensor(t_next, dtype=torch.float32)
        hit = (t_next <= horizon).sum().item()
        pos += int(hit)
        neg += int(t_next.numel() - hit)
    return (neg / pos) if pos else 1.0


@torch.no_grad()
def evaluate(model, loader: Iterable, device: str = "cpu", horizon: float = PRESS_HORIZON) -> dict:
    """验证集上按不同阈值算「现在要不要按」的 P/R/F1，取 F1 最好的阈值。"""
    model.eval()
    probs: list[float] = []
    labels: list[int] = []
    for image, state, _action, t_next in loader:
        _logits, _t, _turn, logits_press = model(image.to(device), state.to(device))
        probs.extend(torch.sigmoid(logits_press).cpu().tolist())
        labels.extend((torch.as_tensor(t_next, dtype=torch.float32) <= horizon).int().tolist())

    best = {"threshold": 0.5, "precision": 0.0, "recall": 0.0, "f1": 0.0}
    for step in range(10, 91, 5):
        threshold = step / 100
        tp = fp = fn = 0
        for prob, label in zip(probs, labels):
            guess = prob >= threshold
            if guess and label:
                tp += 1
            elif guess and not label:
                fp += 1
            elif label:
                fn += 1
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        if f1 > best["f1"]:
            best = {"threshold": threshold, "precision": round(precision, 3), "recall": round(recall, 3), "f1": round(f1, 3)}
    best["positives"] = sum(labels)
    best["samples"] = len(labels)
    return best


def train_one_epoch(
    model,
    loader: Iterable,
    opt,
    device: str = "cpu",
    weights: torch.Tensor | None = None,
    num_classes: int = 4,
    pos_weight: float = 1.0,
    horizon: float = PRESS_HORIZON,
) -> dict:
    model.train()
    ce = nn.CrossEntropyLoss(weight=weights.to(device) if weights is not None else None)
    bce = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(pos_weight, device=device))
    mse = nn.MSELoss()
    total = 0.0
    count = 0
    correct = 0
    time_err = 0.0
    per_class_ok = [0] * num_classes
    per_class_n = [0] * num_classes
    tp = fp = fn = 0
    for image, state, action, t_next in loader:
        image = image.to(device)
        state = state.to(device)
        action = torch.as_tensor(action, device=device)
        t_next = torch.as_tensor(t_next, device=device, dtype=torch.float32).view(-1, 1).clamp(0.0, 2.0)
        press = (t_next <= horizon).float().squeeze(1)
        opt.zero_grad()
        logits, pred_t, _logits_turn, logits_press = model(image, state)
        loss = ce(logits, action) + mse(pred_t, t_next) + bce(logits_press, press)
        loss.backward()
        opt.step()

        n = action.numel()
        total += float(loss) * n
        count += n
        hit = logits.argmax(dim=1) == action
        correct += int(hit.sum())
        time_err += float((pred_t - t_next).abs().sum())
        for cls in range(num_classes):
            mask = action == cls
            per_class_n[cls] += int(mask.sum())
            per_class_ok[cls] += int((hit & mask).sum())

        guess = (torch.sigmoid(logits_press) >= 0.5).float()
        tp += int(((guess == 1) & (press == 1)).sum())
        fp += int(((guess == 1) & (press == 0)).sum())
        fn += int(((guess == 0) & (press == 1)).sum())

    recalls = [ok / cnt for ok, cnt in zip(per_class_ok, per_class_n) if cnt]
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "loss": total / max(count, 1),
        "action_acc": correct / max(count, 1),
        "balanced_acc": sum(recalls) / len(recalls) if recalls else 0.0,
        "time_mae": time_err / max(count, 1),
        "per_class_n": per_class_n,
        "per_class_recall": [round(ok / cnt, 3) if cnt else None for ok, cnt in zip(per_class_ok, per_class_n)],
        "press_precision": round(precision, 3),
        "press_recall": round(recall, 3),
        "press_pos": tp + fn,
        "press_pred": tp + fp,
    }
