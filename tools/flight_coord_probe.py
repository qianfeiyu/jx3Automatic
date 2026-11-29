"""飞行中坐标读取探测：起飞后连续采样，统计命中率与高度变化。"""
from __future__ import annotations
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jx3auto.features.flight.keyclient import KeyClient
from jx3auto.features.flight.coords import read_coords


def main() -> int:
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    ensure_foreground(info.hwnd)
    time.sleep(0.4)

    def read():
        return read_coords(grab_window(info))

    ground = read()
    print("起飞前:", None if ground is None else (round(ground.x), round(ground.y), round(ground.z / 1000)))

    keys.takeoff()
    print("已发起飞，开始采样 8 秒…")
    hits = 0
    total = 0
    samples = []
    started = time.time()
    while time.time() - started < 8.0:
        total += 1
        got = read()
        if got is not None:
            hits += 1
            samples.append((round(time.time() - started, 1), round(got.z / 1000)))
        time.sleep(0.2)
    keys.key_up("w")
    print(f"采样 {total} 次，命中 {hits}（{hits / max(total, 1):.0%}）")
    print("高度序列(秒,米):", samples[:20])
    if samples:
        print(f"高度范围 {min(s[1] for s in samples)} ~ {max(s[1] for s in samples)} 米")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
