"""自动推进器：程序自己按住 W、按节奏发空格，把大轻功一路推过去。

只负责「往前推」和「按节奏」，**不负责转向**——方向要主人自己用鼠标带。

安全设计：
  - 默认 dry-run，只打印不按键（跑干跑先看决策对不对）
  - --go 才真的注入（需要管理员，走 PS/2 端口）
  - 到目标（距离 < arrive）自动停
  - 段位消失超过 1.5 秒（落地）自动停
  - 按 ↑ 次数上限、时长上限都会自动停

    python tools/flight_auto_press.py --seconds 60          # 干跑
    python tools/flight_auto_press.py --seconds 60 --go     # 真按
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.policy import DEFAULT_TABLE, wait_time  # noqa: E402
from jx3auto.features.flight.quest import MarkerDistanceReader  # noqa: E402
from jx3auto.features.flight.stage import StageReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
ARRIVE = 50.0
LANDED_GAP = 1.5


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=60.0)
    parser.add_argument("--go", action="store_true", help="真的按键（需要管理员）")
    parser.add_argument("--interval", type=float, default=0.15)
    parser.add_argument("--max-presses", type=int, default=40)
    parser.add_argument("--wait-airborne", type=float, default=20.0, help="等多久还没起飞就放弃")
    parser.add_argument("--takeoff", action="store_true", help="自己先双击W+空格把轻功起起来")
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])

    import ctypes

    ctypes.windll.user32.ShowWindow(info.hwnd, 9)
    ctypes.windll.user32.SetForegroundWindow(info.hwnd)
    time.sleep(0.8)
    if ctypes.windll.user32.GetForegroundWindow() != info.hwnd:
        print("⚠ 游戏没拿到前台，先点一下游戏窗口再跑")
        return 1

    table = json.loads(Path(DEFAULT_TABLE).read_text(encoding="utf-8"))
    marker = MarkerDistanceReader(ROOT / "templates" / "flight" / "quest" / "marker.png")
    stage_reader = StageReader(
        ROOT / "templates" / "flight" / "stage",
        region=(1140, 392, 1560, 445),
        allow_ocr=True,
        ocr_scale=6.0,
    )

    # 走常驻按键服务（普通权限，不抢焦点）；不再自己提权开 PS/2
    keys = KeyClient() if args.go else None

    if args.takeoff and keys is not None:
        # 自己发起飞：双击 W → 按住 W（轻功必须一直按住）→ 两下空格离地
        keys.takeoff()
        print("已发送起飞指令（双击W + 按住W + 空格）")

    deadline = time.time() + args.seconds
    last_press = 0.0
    start_time = time.time()
    presses = 0
    last_stage_seen = time.time()
    seen_stage = False
    stop_reason = "时间到"
    try:
        while time.time() < deadline:
            frame = grab_window(info)
            distance, _box = marker.read(frame)
            stage_info = stage_reader.read(frame)
            now = time.time()

            if stage_info.stage != 0:
                last_stage_seen = now
                seen_stage = True
            elif seen_stage and now - last_stage_seen > LANDED_GAP:
                stop_reason = "段位消失（落地）"
                break

            if distance is not None and distance <= ARRIVE:
                stop_reason = f"到目标（{distance:.0f} 尺）"
                break

            if presses >= args.max_presses:
                stop_reason = "按满上限"
                break

            # 还没起飞时不按键（免得在地上一顿乱跳），等主人双击 W 起来
            if not seen_stage:
                if now - start_time > args.wait_airborne:
                    stop_reason = "等起飞超时"
                    break
                time.sleep(args.interval)
                continue

            wait = wait_time(table, int(stage_info.stage), int(stage_info.seg))
            if now - last_press >= max(0.4, wait):
                if keys is not None:
                    keys.press("space", hold_ms=40)
                presses += 1
                last_press = now
                print(
                    f"[{time.strftime('%H:%M:%S')}] 按空格 #{presses}"
                    f" · 距目标 {'?' if distance is None else round(distance)} 尺"
                    f" · {stage_info.stage}-{stage_info.seg} 段"
                    f"{'' if keys is not None else '（干跑）'}"
                )
            time.sleep(args.interval)
    except KeyboardInterrupt:
        stop_reason = "手动中断"
    finally:
        if keys is not None:
            keys.key_up("w")  # 收尾一定要松开 W，不然角色一直往前跑

    print(f"结束：{stop_reason}，共按 {presses} 次空格")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

