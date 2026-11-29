"""实机验证：读箭头角度 → 转已知角度 → 看角度变化是否匹配。"""
from __future__ import annotations
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jx3auto.features.flight.keyclient import KeyClient
from jx3auto.features.flight.minimap import MinimapArrow

def main() -> int:
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.4)
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应，先重启")
        return 2
    arrow = MinimapArrow()

    def read():
        return arrow.angle(grab_window(info))

    print("连续读 6 次（看抖动）：")
    vals = []
    for _ in range(6):
        got = read()
        vals.append(got[0] if got else None)
        time.sleep(0.12)
    print("  ", vals)
    base = [v for v in vals if v is not None]
    if not base:
        print("读不到箭头")
        return 3
    base_angle = max(set(base), key=base.count)
    print(f"基准角度 {base_angle}")

    for key, ms, expect in (("]", 240, 45), ("]", 480, 90), ("[", 240, -45)):
        keys.turn_key(key, ms)
        time.sleep(0.9)
        got = read()
        if not got:
            print(f"  按 {key} {ms}ms 后读不到")
            continue
        delta = (got[0] - base_angle + 180) % 360 - 180
        print(f"  按 {key} {ms}ms（期望 {expect:+d} 度）→ 实测变化 {delta:+.0f} 度")
        base_angle = got[0]
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
