"""从一段录像里挑出「接近目标」的片段，算滑翔比。

背景：录的时候人可能反复飞远又飞回，整段平均没有意义，
必须按「离目标远 → 距离在缩短」切成若干接近段，每段单独算。

目标位置取「界面距离最小时刻的坐标」——那一刻人就在目标旁边。
"""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from jx3auto.features.flight.coords import filter_jumps

COORDS = Path(r"F:\work\jx3Automatic\data\flights\quest2_234226\coords.jsonl")
QUEST = Path(r"F:\work\jx3Automatic\data\flights\quest2_234226\quest.jsonl")


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    rows = filter_jumps(load(COORDS))
    quest = [(float(r["ts"]), float(r["distance"])) for r in load(QUEST) if r.get("distance") is not None]
    if len(rows) < 20:
        print("坐标太少")
        return 1

    def pos(row):
        return float(row["x"]), float(row["y"]), float(row["z"]) / 1000.0

    # 目标 = 界面距离最小时刻最近的坐标
    nearest_t = min(quest, key=lambda q: q[1])[0] if quest else None
    if nearest_t is None:
        target = pos(rows[-1])
    else:
        anchor = min(rows, key=lambda r: abs(float(r["ts"]) - nearest_t))
        target = pos(anchor)
    print("目标位置(坐标单位):", round(target[0]), round(target[1]), "高度", round(target[2], 1), "米")

    series = []
    for row in rows:
        x, y, z = pos(row)
        d = ((x - target[0]) ** 2 + (y - target[1]) ** 2) ** 0.5
        series.append((float(row["ts"]), d, z))
    t0 = series[0][0]
    series = [(t - t0, d, z) for t, d, z in series]

    print("距离范围: 最小", round(min(d for _t, d, _z in series)), "最大", round(max(d for _t, d, _z in series)))
    print("高度范围:", round(min(z for _t, _d, z in series), 1), "~", round(max(z for _t, _d, z in series), 1))

    # 按 1 秒窗口找「距离在缩短、高度在下降」的片段
    ratios: list[tuple[float, float, float]] = []  # (t, 缩短量, 降高)
    i = 0
    window = 1.0
    while i < len(series) - 1:
        t, d, z = series[i]
        j = i + 1
        while j < len(series) and series[j][0] - t < window:
            j += 1
        if j >= len(series):
            break
        t2, d2, z2 = series[j]
        close = d - d2
        drop = z - z2
        if close > 30 and drop > 0.5:
            ratios.append((round(t, 1), round(close), round(drop, 2)))
        i = j

    print(f"\n找到 {len(ratios)} 个「接近且下降」的窗口")
    if not ratios:
        return 0
    values = [c / drop for _t, c, drop in ratios]
    print("滑翔比（坐标单位/米）: 中位", round(statistics.median(values), 1),
          "| p25", round(sorted(values)[len(values) // 4], 1),
          "| p75", round(sorted(values)[3 * len(values) // 4], 1))
    for item in ratios[:10]:
        print("  t=%5.1f 缩短 %5.0f 单位, 降高 %5.2f 米 → 比值 %.0f" % (item[0], item[1], item[2], item[1] / item[2]))

    # 若同时有界面距离，顺便标定「1 尺 = 多少坐标单位」
    if len(quest) >= 5:
        pairs = []
        for ts, dist in quest:
            tt = ts - t0
            anchor = min(series, key=lambda s: abs(s[0] - tt))
            if abs(anchor[0] - tt) <= 0.5:
                pairs.append((dist, anchor[1]))
        if len(pairs) >= 3:
            ratios_unit = [u / dd for dd, u in pairs if dd > 0.5]
            print("\n尺→坐标单位 换算样本:", [(round(dd, 1), round(u)) for dd, u in pairs[:6]])
            if ratios_unit:
                print("  1 尺 ≈", round(statistics.median(ratios_unit), 2), "坐标单位")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
