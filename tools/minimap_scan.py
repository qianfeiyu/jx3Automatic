"""自动采标定数据：每次转固定角度，记录箭头读数。

用途：不追求「一次读准」，而是先拿到「读数 ↔ 真实转角」的对应关系，
再用它反推映射（或直接用闭环：转一点、读一次、直到对准）。
"""
from __future__ import annotations
import json, os, sys, time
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
        return None if got is None else round(got[0], 1)

    rows = []
    for step in range(13):
        angle = read()
        rows.append({"step": step, "turn_ms": step * 240, "angle": angle})
        print(f"  第 {step:>2} 步（累计转 {step * 240:>4} ms）角度 {angle}")
        if step < 12:
            keys.turn_key("]", 240)
            time.sleep(0.55)
    out = Path("debug/minimap_scan.json")
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已保存 {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
