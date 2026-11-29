"""把训练过程画出来：loss 曲线 + 验证集样本的预测对照。

用途是「让人亲眼看见训练在发生什么」，不是给训练脚本本身用的。
输出到 debug/flight_demo/：
  curve.png    每轮的 loss / 动作准确率 / press F1
  samples.png  验证集抽 12 帧，标注真实值与模型预测
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

import torch
from PIL import Image, ImageDraw, ImageFont
from torch.utils.data import DataLoader, Subset

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.dataset import FlightDataset, split_episodes  # noqa: E402
from jx3auto.features.flight.model import FlightNet  # noqa: E402
from jx3auto.features.flight.train import (  # noqa: E402
    PRESS_HORIZON,
    class_weights,
    evaluate,
    press_pos_weight,
    train_one_epoch,
)

OUT = Path(r"F:\work\jx3Automatic\debug\flight_demo")
DATA = Path(r"F:\work\jx3Automatic\data\flights")
FONT_PATH = r"C:\Windows\Fonts\msyh.ttc"
EPOCHS = 8


def font(size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def draw_curve(history: list[dict], out: Path) -> None:
    width, height = 900, 420
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    f, small = font(18), font(14)

    left, right, top, bottom = 70, width - 30, 40, height - 60
    draw.rectangle([left, top, right, bottom], outline="#cccccc")
    for i in range(5):
        y = top + (bottom - top) * i / 4
        draw.line([left, y, right, y], fill="#eeeeee")
    draw.text((left, 12), "训练曲线（左：loss，右：动作准确率 / 按下的 F1）", fill="black", font=f)

    losses = [row["loss"] for row in history]
    accs = [row["action_acc"] for row in history]
    f1s = [row["f1"] for row in history]

    def line(values, color, lo, hi):
        pts = []
        n = max(len(values) - 1, 1)
        for i, v in enumerate(values):
            x = left + (right - left) * i / n
            y = bottom - (bottom - top) * (v - lo) / max(hi - lo, 1e-6)
            pts.append((x, y))
        draw.line(pts, fill=color, width=3)
        return pts

    loss_pts = line(losses, "#d62728", min(losses) * 0.9, max(losses) * 1.05)
    line(accs, "#1f77b4", 0, 1)
    line(f1s, "#2ca02c", 0, 1)

    for i, row in enumerate(history):
        x = left + (right - left) * i / max(len(history) - 1, 1)
        draw.text((x - 22, bottom + 8), f"{i + 1}", fill="#666666", font=small)
    draw.text((left - 55, bottom - 10), "epoch", fill="#666666", font=small)

    legend = [
        ("loss", "#d62728", round(losses[-1], 3)),
        ("动作准确率", "#1f77b4", round(accs[-1], 3)),
        ("按下 F1", "#2ca02c", round(f1s[-1], 3)),
    ]
    for i, (name, color, value) in enumerate(legend):
        y = top + 10 + i * 22
        draw.line([right - 210, y + 8, right - 180, y + 8], fill=color, width=4)
        draw.text((right - 172, y), f"{name}: {value}", fill="black", font=small)

    image.save(out)
    print("saved", out, "loss points:", [(round(x, 2), round(y)) for x, y in loss_pts[:3]])


def draw_samples(model, dataset: FlightDataset, indices: list[int], device: str, out: Path) -> None:
    cols, rows = 4, 3
    cell_w, cell_h = 340, 210
    image = Image.new("RGB", (cols * cell_w, rows * cell_h + 34), "white")
    draw = ImageDraw.Draw(image)
    f, small = font(15), font(13)
    draw.text((10, 8), "验证集抽样：真实「距下一次按键」vs 模型判断的「现在要不要按」", fill="black", font=f)

    model.eval()
    for slot, index in enumerate(indices[: cols * rows]):
        img_tensor, state, action, t_next = dataset[index]
        with torch.no_grad():
            _a, pred_t, _turn, logits_press = model(
                img_tensor.unsqueeze(0).to(device), state.unsqueeze(0).to(device)
            )
        prob = float(torch.sigmoid(logits_press).item())
        # 反归一化：CHW float → HWC uint8
        array = (img_tensor.permute(1, 2, 0).numpy() * 255).clip(0, 255).astype("uint8")
        frame = Image.fromarray(array).resize((320, 180))
        col, row = slot % cols, slot // cols
        x, y = col * cell_w + 10, row * cell_h + 34
        image.paste(frame, (x, y))
        since = float(state[8]) * 3.0
        hit = prob >= 0.5
        truth = float(t_next) <= PRESS_HORIZON
        draw.text(
            (x, y + 186),
            f"距上次按键 {since:.2f}s · 真实再等 {float(t_next):.2f}s",
            fill="black",
            font=small,
        )
        mark = "✓" if hit == truth else "✗"
        draw.text(
            (x + 230, y + 186),
            f"P(按)={prob:.2f} {mark}",
            fill="#2ca02c" if hit == truth else "#d62728",
            font=small,
        )
    image.save(out)
    print("saved", out)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    episodes = sorted(p for p in DATA.glob("*") if (p / "frames").is_dir())
    train_eps, val_eps = split_episodes(episodes, val_ratio=0.2)
    train_ds, val_ds = FlightDataset(train_eps), FlightDataset(val_eps)
    print(f"episodes={len(episodes)} train={len(train_ds)} val={len(val_ds)}")

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = FlightNet().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=1e-3)
    loader = DataLoader(train_ds, batch_size=32, shuffle=True)
    weights = class_weights(train_ds)
    pos_weight = press_pos_weight(loader)

    history = []
    for epoch in range(EPOCHS):
        stats = train_one_epoch(model, loader, opt, device=device, weights=weights, pos_weight=pos_weight)
        report = evaluate(model, DataLoader(val_ds, batch_size=64), device=device)
        history.append(
            {"loss": stats["loss"], "action_acc": stats["action_acc"], "f1": report["f1"]}
        )
        print(
            f"epoch {epoch + 1}: loss={stats['loss']:.3f} acc={stats['action_acc']:.3f} "
            f"press F1={report['f1']:.2f} (P={report['precision']:.2f} R={report['recall']:.2f})"
        )

    draw_curve(history, OUT / "curve.png")
    random.seed(7)
    draw_samples(model, val_ds, random.sample(range(len(val_ds)), 12), device, OUT / "samples.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
