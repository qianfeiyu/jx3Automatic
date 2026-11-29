"""录一条路线（交给提权按键服务去录，它才能收到高完整性窗口的按键）。

为什么不直接跑 flight_record_task.py：剑三是高完整性进程，普通权限的进程收不到
真实键盘事件，keys.jsonl 会是空的。所以让已经提权的按键服务去 spawn 录制器。

用法：
  python tools/route_record.py --seconds 90        # 90 秒后自动停，期间你正常操作
  python tools/route_record.py --seconds 90 --label quyang_roundtrip

录完会打印这条路线的基本信息（按键条数、时长、起点终点），可以接着跑：
  python tools/route_replay.py --route <录制目录> --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
import math  # noqa: E402

from jx3auto.features.flight.replay import (  # noqa: E402
    find_takeoff,
    initial_bearing,
    load_route,
    sanitize_timeline,
    timeline_duration,
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=90.0, help="录多久")
    parser.add_argument("--countdown", type=int, default=10, help="倒计时几秒后开录")
    parser.add_argument("--label", default="", help="给这条路线起个名字（目录后缀）")
    parser.add_argument("--out", default="", help="直接指定输出目录")
    args = parser.parse_args()

    stamp = time.strftime("%m%d-%H%M%S")
    out = Path(args.out) if args.out else ROOT / "data" / "flights" / (
        f"route_{args.label}_{stamp}" if args.label else f"route_{stamp}"
    )

    keys = KeyClient()
    if not keys.ping():
        print("按键服务没在跑：python tools/keyserver_ctl.py start")
        return 2

    keys._send({"action": "record", "seconds": int(args.seconds),
                "countdown": int(args.countdown), "out": str(out)})
    print(f"已通知按键服务：{args.countdown} 秒倒计时后开录 {args.seconds:.0f} 秒 → {out}")
    print("现在去做你要录的那段（游戏保持在前台），录完自动停。")

    deadline = time.time() + args.seconds + 40
    while time.time() < deadline:
        time.sleep(2.0)
        if out.exists() and (out / "meta.json").exists():
            break

    if not (out / "keys.jsonl").exists():
        print(f"没找到 keys.jsonl。检查 {out} 是否存在、以及录制时游戏是否在前台。")
        return 3

    route = load_route(out)
    print("\n录制完成：")
    print(f"  目录 {out}")
    print(f"  按键 {len(route['events'])} 条 · 时长 {timeline_duration(route['timeline']):.1f} 秒"
          f" · 轨迹点 {len(route['track'])} 个")
    if route["track"]:
        print(f"  起点 ({route['track'][0][1]:.0f}, {route['track'][0][2]:.0f})"
              f" → 终点 ({route['track'][-1][1]:.0f}, {route['track'][-1][2]:.0f})")
    # 质量检查：录完当场告诉主人这条能不能用
    track = route["track"]
    if track:
        total = sum(math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(track, track[1:]))
        takeoff = find_takeoff(track)
        bearing = initial_bearing(track)
        print(f"  轨迹总长 {total / 65:.0f} 尺 · 起飞时刻 {takeoff:.1f} 秒"
              if takeoff is not None else f"  轨迹总长 {total / 65:.0f} 尺（没检测到起飞）")
        if bearing is not None:
            print(f"  起飞朝向 {bearing:.1f}°")
        if takeoff is not None and takeoff > 3.0:
            print(f"  （开头 {takeoff:.1f} 秒是站着不动，回放时会自动剪掉）")
    _clean, dropped = sanitize_timeline(route["timeline"])
    if dropped:
        print(f"  ⚠️ 有 {dropped} 个「滑行中按空格」事件，回放会触发大提升——回放时会自动剔除")

    if not route["usable"]:
        print("  ⚠️ 这条不可用（按键太少或没有坐标）：确认录制时游戏在前台、用的是真键盘")
        return 4
    print(f"\n下一步：python tools/route_replay.py --route {out} --dry-run")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
