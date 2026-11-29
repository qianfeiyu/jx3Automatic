"""实机教练：读路引距离 + 当前高度 + 段位，给出「继续飞 / 准备下降 / 该降了」的建议。

方案 B 的验证：明天接一个任务 → 从远处飞向路引 → 看它给的建议和你的实际操作对不对得上。
只读屏幕、不按键。

    python tools/flight_quest_coach.py --seconds 120

会同时把每次采样写进 debug/quest_coach_<时间>.jsonl，方便事后对照。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jx3auto.features.flight.coach import advise  # noqa: E402
from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.quest import MarkerDistanceReader  # noqa: E402
from jx3auto.features.flight.stage import STAGE_NAMES, StageReader  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=120.0)
    parser.add_argument("--interval", type=float, default=0.5)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    # 独立进程里跑，先自己把游戏切前台，否则截到的全是 DSH 窗口
    import ctypes

    ctypes.windll.user32.ShowWindow(info.hwnd, 9)
    ctypes.windll.user32.SetForegroundWindow(info.hwnd)
    time.sleep(0.8)
    if ctypes.windll.user32.GetForegroundWindow() != info.hwnd:
        print("⚠ 游戏没拿到前台，截到的会是别的窗口")
    marker = MarkerDistanceReader(ROOT / "templates" / "flight" / "quest" / "marker.png")
    stage_reader = StageReader(
        ROOT / "templates" / "flight" / "stage",
        region=(1140, 392, 1560, 445),
        allow_ocr=True,
        ocr_scale=6.0,
    )

    log_path = ROOT / "debug" / f"quest_coach_{time.strftime('%H%M%S')}.jsonl"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + args.seconds
    last_line = None
    with log_path.open("w", encoding="utf-8", newline="\n") as log:
        while time.time() < deadline:
            frame = grab_window(info)
            coord = read_coords(frame)
            distance, box = marker.read(frame)
            stage_info = stage_reader.read(frame)
            height = coord.z / 1000.0 if coord else None
            line = advise(distance, height or 0.0, int(stage_info.stage))
            log.write(
                json.dumps(
                    {
                        "ts": round(time.time(), 3),
                        "distance": distance,
                        "height": round(height, 1) if height is not None else None,
                        "stage": int(stage_info.stage),
                        "seg": int(stage_info.seg),
                    },
                    ensure_ascii=False,
                )
                + "\n"
            )
            log.flush()
            dist_text = f"距离 {distance:>6.0f} 尺" if distance is not None else "距离    ? 尺"
            height_text = f"高度 {height:7.1f} 米" if height is not None else "高度    ? 米"
            shown = f"{dist_text} · {height_text}"
            if shown != last_line:
                stage_name = STAGE_NAMES.get(int(stage_info.stage), "无")
                print(f"[{time.strftime('%H:%M:%S')}] {shown} · {stage_name}{stage_info.seg or ''}段 → {line}")
                last_line = shown
            time.sleep(args.interval)
    print("采样已写入", log_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
