"""纯转向测试：只把「N尺」文字压到屏幕中央，不移动、不起飞。

    python tools/align_test.py --seconds 20
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.distmark import DistanceTextMarker  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.steering import (  # noqa: E402
    deg_to_ms,
    turn_degrees,
    turn_key_for,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--dry", action="store_true")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    marker = DistanceTextMarker(ROOT / "templates" / "flight" / "quest" / "chi.png")
    keys = None if args.dry else KeyClient()

    deadline = time.time() + args.seconds
    last_turn = 0.0
    miss = 0
    while time.time() < deadline:
        frame = grab_window(info)
        anchor = marker.anchor(frame)
        now = time.time()
        # 二值化匹配的分数大约 0.65~1.0，门槛取 0.62
        if anchor is None or anchor[2] < 0.62:
            # 看不到（或分数低=误匹配）：沿一个方向扫视，每次 30 度
            print(f"[{time.strftime('%H:%M:%S')}] 看不到“N尺”文字，扫视 30 度", flush=True)
            if keys is not None and now - last_turn >= 0.5:
                keys.turn_key(turn_key_for(30), deg_to_ms(30))
                last_turn = now
                miss += 1
            time.sleep(0.25)
            continue
        miss = 0
        cx, cy, score = anchor
        err = (cx - frame.shape[1] / 2.0) / (frame.shape[1] / 2.0)
        degrees = turn_degrees(err)
        print(
            f"[{time.strftime('%H:%M:%S')}] 「尺」在 ({cx},{cy}) 分数 {score:.2f}"
            f" · 偏 {err:+.2f} · 需转 {degrees:+.0f} 度",
            flush=True,
        )
        if degrees and now - last_turn >= 0.4 and keys is not None:
            key = turn_key_for(degrees)
            hold = deg_to_ms(degrees)
            keys.turn_key(key, hold)
            last_turn = now
            print(f"     → 按 {key} {hold}ms", flush=True)
        time.sleep(0.15)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
