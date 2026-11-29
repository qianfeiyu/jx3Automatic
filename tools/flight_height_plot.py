"""把高度序列画成曲线，并找出爬升/下降的周期（看「每段先爬后降」的锯齿）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_PATH = r"C:\Windows\Fonts\msyh.ttc"


def font(size: int):
    try:
        return ImageFont.truetype(FONT_PATH, size)
    except Exception:  # noqa: BLE001
        return ImageFont.load_default()


def main(argv: list[str]) -> int:
    episode = Path(argv[0])
    rows = [
        json.loads(line)
        for line in (episode / "coords.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if not rows:
        print("没有坐标")
        return 1
    t0 = rows[0]["ts"]
    series = [(r["ts"] - t0, r["z"] / 1000.0) for r in rows]
    times = [s[0] for s in series]
    heights = [s[1] for s in series]

    # 先平滑（0.3 秒窗口），否则平台上的 0.1 米抖动会被当成波峰
    smoothed = []
    window = 3
    for i in range(len(heights)):
        lo, hi = max(0, i - window), min(len(heights), i + window + 1)
        smoothed.append(sum(heights[lo:hi]) / (hi - lo))

    # 找局部极值，且要求「突出度」够大（至少 4 米），滤掉小抖动
    peaks, troughs = [], []
    for i in range(6, len(smoothed) - 6):
        window = smoothed[i - 6 : i + 7]
        if smoothed[i] == max(window) and smoothed[i] - min(window) > 4:
            peaks.append((series[i][0], smoothed[i]))
        if smoothed[i] == min(window) and max(window) - smoothed[i] > 4:
            troughs.append((series[i][0], smoothed[i]))

    print(f"样本 {len(series)} | 时长 {times[-1]:.1f}s | 高度 {min(heights):.1f}~{max(heights):.1f}")
    print(f"波峰 {len(peaks)} 个，波谷 {len(troughs)} 个")

    # 相邻波谷→波峰→波谷，构成一个「一段」
    amplitudes = []
    for i in range(1, min(len(peaks), len(troughs))):
        amp = peaks[i][1] - min(troughs[i - 1][1], troughs[i][1] if i < len(troughs) else peaks[i][1])
        if amp > 3:
            amplitudes.append(amp)
    if amplitudes:
        print("每个周期的爬升幅度: 中位", round(float(np.median(amplitudes)), 1),
              "米，范围", round(min(amplitudes), 1), "~", round(max(amplitudes), 1))

    # 画图
    W, H = 1400, 620
    left, right, top, bottom = 80, W - 230, 40, H - 60
    img = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(img)
    f, small = font(19), font(14)

    hmin, hmax = min(heights) - 2, max(heights) + 2
    tmax = times[-1]

    def sx(t):
        return left + (right - left) * t / max(tmax, 1e-6)

    def sy(h):
        return bottom - (bottom - top) * (h - hmin) / max(hmax - hmin, 1e-6)

    for i in range(5):
        h = hmin + (hmax - hmin) * i / 4
        y = sy(h)
        draw.line([left, y, right, y], fill="#eeeeee")
        draw.text((12, y - 8), f"{h:.0f} m", fill="#666666", font=small)
    for i in range(6):
        t = tmax * i / 5
        x = sx(t)
        draw.line([x, top, x, bottom], fill="#f4f4f4")
        draw.text((x - 12, bottom + 8), f"{t:.0f}s", fill="#666666", font=small)

    draw.line([(sx(t), sy(h)) for t, h in series], fill="#1f77b4", width=2)
    for t, h in peaks:
        draw.ellipse([sx(t) - 3, sy(h) - 3, sx(t) + 3, sy(h) + 3], fill="#d62728")
    for t, h in troughs:
        draw.ellipse([sx(t) - 3, sy(h) - 3, sx(t) + 3, sy(h) + 3], fill="#2ca02c")

    draw.text((left, 12), f"{episode.name} 高度曲线（红=波峰 绿=波谷）", fill="black", font=f)
    legend = [("高度", "#1f77b4"), ("波峰", "#d62728"), ("波谷", "#2ca02c")]
    for i, (name, color) in enumerate(legend):
        y = top + 12 + i * 24
        draw.line([right + 20, y + 8, right + 50, y + 8], fill=color, width=4)
        draw.text((right + 58, y), name, fill="black", font=small)
    draw.text((right + 20, top + 100), f"波动 {max(heights) - min(heights):.1f} 米", fill="black", font=small)
    draw.text((right + 20, top + 126), f"波峰 {len(peaks)} 个", fill="black", font=small)
    if amplitudes:
        draw.text((right + 20, top + 152), f"周期幅度中位 {np.median(amplitudes):.0f} 米", fill="black", font=small)

    out = Path(r"F:\work\jx3Automatic\debug\height_curve.png")
    img.save(out)
    print("saved", out)

    # 再画一张放大版：取高度变化最剧烈的 26 秒
    best_t, best_span = 0.0, 0.0
    for t, _h in series:
        window = [h for tt, h in series if t <= tt <= t + 26]
        if window and max(window) - min(window) > best_span:
            best_span = max(window) - min(window)
            best_t = t
    zoom = [(t, h) for t, h in series if best_t <= t <= best_t + 26]
    if zoom:
        W2, H2 = 1400, 560
        left2, right2, top2, bottom2 = 80, W2 - 60, 40, H2 - 60
        img2 = Image.new("RGB", (W2, H2), "white")
        d2 = ImageDraw.Draw(img2)
        hmin2 = min(h for _t, h in zoom) - 1
        hmax2 = max(h for _t, h in zoom) + 1

        def sx2(t):
            return left2 + (right2 - left2) * (t - best_t) / 26

        def sy2(h):
            return bottom2 - (bottom2 - top2) * (h - hmin2) / max(hmax2 - hmin2, 1e-6)

        for i in range(5):
            h = hmin2 + (hmax2 - hmin2) * i / 4
            d2.line([left2, sy2(h), right2, sy2(h)], fill="#eeeeee")
            d2.text((12, sy2(h) - 8), f"{h:.0f} m", fill="#666666", font=small)
        for i in range(7):
            t = best_t + 26 * i / 6
            d2.line([sx2(t), top2, sx2(t), bottom2], fill="#f4f4f4")
            d2.text((sx2(t) - 14, bottom2 + 8), f"{t:.0f}s", fill="#666666", font=small)
        d2.line([(sx2(t), sy2(h)) for t, h in zoom], fill="#1f77b4", width=2)
        for t, h in zoom:
            x, y = sx2(t), sy2(h)
            d2.ellipse([x - 1, y - 1, x + 1, y + 1], fill="#1f77b4")
        d2.text((left2, 12), f"{episode.name} 放大：高度变化最大的 26 秒（波动 {best_span:.0f} 米）", fill="black", font=f)
        out2 = Path(r"F:\work\jx3Automatic\debug\height_zoom.png")
        img2.save(out2)
        print("saved", out2, "窗口起点", round(best_t, 1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
