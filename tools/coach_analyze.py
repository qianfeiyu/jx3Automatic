"""分析一次教练记录：距离/高度采样率、下降起点、建议阈值是否合适。"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    path = Path(argv[0])
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    dist = [r for r in rows if r.get("distance") is not None]
    height = [r for r in rows if r.get("height") is not None]
    print("总采样", len(rows), "| 距离", len(dist), f"({len(dist)/max(len(rows),1):.0%})",
          "| 高度", len(height), f"({len(height)/max(len(rows),1):.0%})")
    if dist:
        print("距离范围", round(min(r["distance"] for r in dist)), "~", round(max(r["distance"] for r in dist)))
    if not height:
        return 0
    values = [round(r["height"], 1) for r in height]
    print("高度序列", values)
    peak_index = values.index(max(values))
    print("峰值", max(values), "在序列第", peak_index, "个样本；末值", values[-1])
    # 找「从峰值开始持续下降」的起点对应的距离
    if peak_index + 1 < len(height):
        for row in height[peak_index:]:
            if row.get("distance") is not None:
                print("峰值时刻附近距离", round(row["distance"]), "尺")
                break
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
