"""打印某一集的坐标序列，检查跳变与截断。"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    episode = Path(argv[0])
    rows = [
        json.loads(line)
        for line in (episode / "coords.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    print(f"{episode.name}: {len(rows)} 条")
    prev = None
    jumps = 0
    for row in rows:
        x, y = round(row["x"]), round(row["y"])
        z = round(row["z"] / 1000)
        mark = ""
        if prev is not None:
            delta = max(abs(x - prev[0]), abs(y - prev[1]))
            if delta > 600:
                mark = f"  <-- 跳 {delta}"
                jumps += 1
        print(f"  {x:>7} {y:>7} {z:>6}{mark}")
        prev = (x, y)
    print(f"跳变 {jumps} 次")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
