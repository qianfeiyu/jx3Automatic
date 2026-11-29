"""把小地图箭头转到指定罗盘方位（闭环）。

罗盘方位 = 箭头读数 + arrow_offset（models/compass.json，已标定 55.1 度）
0=北 90=东 180=南 270=西
"""
from __future__ import annotations
import argparse, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jx3auto.features.flight.arrow_heading import MinimapHeading
from jx3auto.features.flight.keyclient import KeyClient
from jx3auto.features.flight.steering import deg_to_ms, turn_key_for

ROOT = Path(__file__).resolve().parents[1]


def normalize(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--compass", type=float, required=True)
    parser.add_argument("--tolerance", type=float, default=6.0)
    parser.add_argument("--rounds", type=int, default=8)
    args = parser.parse_args()

    offset = float(json.loads((ROOT / "models" / "compass.json").read_text(encoding="utf-8"))["arrow_offset"])
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    keys = KeyClient()
    if not keys.ping():
        print("按键服务无响应")
        return 2
    heading = MinimapHeading()

    def read(reset: bool = False) -> float | None:
        # 转向之后必须清掉缓存：突变过滤会把「真实的大幅转动」当成识别失败，
        # 导致读数一直停在旧值（实测每轮要转 96 度，超过 65 度阈值就被丢了）
        if reset:
            heading._last = None
        got = heading.angle(grab_window(info))
        return None if got is None else (got + offset) % 360.0

    for round_index in range(1, args.rounds + 1):
        now = read(reset=round_index > 1)
        if now is None:
            print("读不到箭头")
            return 3
        diff = normalize(args.compass - now)
        print(f"  第 {round_index} 轮：方位 {now:.1f} 差 {diff:+.1f}")
        if abs(diff) <= args.tolerance:
            print(f"已对正（误差 {diff:+.1f} 度）")
            return 0
        keys.ping()  # 先把游戏拉回前台，否则按键送不进游戏
        time.sleep(0.12)
        # 只转 80%：实测单次转动有 ±10 度抖动，转满容易过头、来回摆
        keys.turn_key(turn_key_for(diff), deg_to_ms(diff * 0.8))
        time.sleep(0.55)
    print("轮次用尽")
    return 4


if __name__ == "__main__":
    raise SystemExit(main())
