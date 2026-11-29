"""实机验证：连续多次转固定角度，看读数变化是否一致（线性度）。"""
from __future__ import annotations
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jx3auto.features.flight.keyclient import KeyClient
from jx3auto.features.flight.minimap import MinimapArrow


def main() -> int:
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    arrow = MinimapArrow()

    def read():
        keys.ping()
        time.sleep(0.1)
        got = arrow.angle(grab_window(info))
        return None if got is None else got[0]

    prev = read()
    if prev is None:
        print("读不到箭头")
        return 3
    print(f"起始 {prev:+7.1f}")
    deltas = []
    for step in range(1, 9):
        keys.turn_key("]", 240)
        time.sleep(0.7)
        now = read()
        if now is None:
            print(f"  第 {step} 步读不到")
            continue
        delta = (now - prev + 180) % 360 - 180
        deltas.append(delta)
        print(f"  第 {step} 步：{prev:+7.1f} → {now:+7.1f}  变化 {delta:+7.1f}")
        prev = now
    if deltas:
        import statistics
        print(f"\n每步变化：中位 {statistics.median(deltas):+.1f}  最小 {min(deltas):+.1f}  最大 {max(deltas):+.1f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
