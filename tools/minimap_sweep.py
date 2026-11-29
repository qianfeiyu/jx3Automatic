"""转一整圈并高速采样小地图，用来建立「角度参考图集」。

做法：按住转向键不放，让角色匀速转一圈；同时以最高频率截取小地图区域。
按住期间的转速基本恒定，所以样本在角度上近似均匀分布。

产物：debug/sweep/000.png ... + index.json（含每张的时间戳）
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.minimap import DEFAULT_BOX  # noqa: E402

OUT = ROOT / "debug" / "sweep"


def main() -> int:
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2

    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.png"):
        old.unlink()

    x, y, w, h = DEFAULT_BOX
    records = []
    keys.key_down("]")
    started = time.time()
    try:
        while time.time() - started < 2.6:
            frame = grab_window(info)
            crop = frame[y : y + h, x : x + w]
            if crop.size == 0:
                continue
            index = len(records)
            Path(OUT / f"{index:03d}.png").write_bytes(cv2_encode(crop))
            records.append({"index": index, "t": round(time.time() - started, 4)})
    finally:
        keys.key_up("]")

    (OUT / "index.json").write_text(
        json.dumps({"count": len(records), "span": records[-1]["t"] if records else 0, "frames": records},
                   ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    print(f"采到 {len(records)} 帧，历时 {records[-1]['t'] if records else 0:.2f} 秒 → {OUT}")
    return 0


def cv2_encode(image):
    import cv2

    ok, buffer = cv2.imencode(".png", image)
    if not ok:
        raise RuntimeError("编码失败")
    return buffer.tobytes()


if __name__ == "__main__":
    raise SystemExit(main())
