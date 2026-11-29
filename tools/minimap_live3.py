"""实机验证：每次读画面之前用 ping 把游戏拉回前台，再读箭头角度。"""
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
        time.sleep(0.12)
        return arrow.angle(grab_window(info))

    base = read()
    if base is None:
        print("读不到箭头")
        return 3
    print(f"起始角度 {base[0]:+.1f} 框 {base[1]}")

    for key, ms, expect in (("]", 240, 45), ("]", 480, 90), ("[", 480, -90)):
        keys.turn_key(key, ms)
        time.sleep(0.8)
        got = read()
        if got is None:
            print(f"  按 {key} {ms}ms 后读不到")
            continue
        delta = (got[0] - base[0] + 180) % 360 - 180
        print(f"  按 {key} {ms}ms（期望 {expect:+d}）→ 实测 {delta:+.0f} 度，当前角 {got[0]:+.1f}")
        base = got
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
