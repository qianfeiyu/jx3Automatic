"""按坐标导航飞行（v3）：起飞前先转向对齐，飞行中持续用图标纠偏。

设计要点（都是踩坑换来的）：
  ① **先对齐再起飞**：路引图标不在屏幕中央就先转，对齐了才起飞，否则一起飞就是歪的。
  ② **转向不受坐标影响**：坐标读不到时照样能转向、能维持高度，不能整轮跳过。
  ③ **坐标只信多样本**：单帧会漏位，起点用前 5 个样本中位数，逐帧做跳变过滤 + 三样本中位。
  ④ 高度用坐标 z（毫米→米，准确）：爬到目标上方 climb-alt 米再巡航。
  ⑤ 降落：T4 按 Shift 进 T5；降不下去就松 W 退出轻功落地（有超时兜底）。
  ⑥ 到位必须「落地 + 高差小 + 水平真的近」三条同时成立。

用法：
    python tools/flight_nav.py --target 纯阳日常-柒柒 --go --takeoff --seconds 90
"""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.distmark import DistanceTextMarker  # noqa: E402
from jx3auto.features.flight.geo import ProgressTracker, height_gap_meters, horizontal  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.quest import MarkerDistanceReader  # noqa: E402
from jx3auto.features.flight.stage import StageReader  # noqa: E402
from jx3auto.features.flight.steering import deg_to_ms, offset, turn_degrees, turn_key_for  # noqa: E402
from jx3auto.features.flight.targets import load as load_targets  # noqa: E402

CLIMB_ALT = 30.0       # 巡航高度：比落点高多少米
ALT_TOLERANCE = 12.0   # 掉高超过这么多补一次
JUMP_GAP = 0.40
CLIMB_GAP = 0.50
BLIND_GAP = 0.55       # 坐标读不到时的盲按节奏
RECOVER_GAP = 0.65
SHIFT_GAP = 1.20
TURN_GAP = 0.25
LANDED_GAP = 1.2
DESCEND_PROGRESS = 0.80
DESCEND_TIMEOUT = 16.0
ARRIVED_ALT = 8.0
ALIGN_TOLERANCE = 0.08
ALIGN_TIMEOUT = 8.0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--target", required=True)
    parser.add_argument("--go", action="store_true")
    parser.add_argument("--takeoff", action="store_true")
    parser.add_argument("--seconds", type=float, default=90.0)
    parser.add_argument("--climb-alt", type=float, default=CLIMB_ALT)
    parser.add_argument("--no-steer", action="store_true")
    args = parser.parse_args()

    data = load_targets()
    target = data.get("targets", {}).get(args.target)
    if not target:
        print(f"目标点表里没有「{args.target}」，现有：{list(data.get('targets', {}))}")
        return 1

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.5)

    stage_reader = StageReader(
        ROOT / "templates" / "flight" / "stage",
        region=(1140, 392, 1560, 445),
        allow_ocr=True,
        ocr_scale=6.0,
    )
    # 转向信号用「N尺」文字里的「尺」字（模板匹配 1.0 分），
    # 绿色菱形和草地/UI 分不开，实测全是误匹配
    marker = DistanceTextMarker(ROOT / "templates" / "flight" / "quest" / "chi.png")
    keys = KeyClient() if args.go else None
    tracker = ProgressTracker(window=4.0)

    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    def steer_once(frame, *, reason: str = "") -> float | None:
        """读一次图标位置并转向；返回偏移量（None = 看不到图标）。"""
        anchor = marker.anchor(frame)
        err = None if anchor is None else (anchor[0] - frame.shape[1] / 2.0) / (frame.shape[1] / 2.0)
        if keys is not None and not args.no_steer and err is not None:
            degrees = turn_degrees(err)
            if degrees:
                keys.turn_key(turn_key_for(degrees), deg_to_ms(degrees))
        if reason:
            log(f"转向校准{reason} · 图标偏 {err if err is None else round(err, 2)}")
        return err

    # ---------------- 起飞前：先转正 ----------------------------------
    align_start = time.time()
    aligned = False
    while time.time() - align_start < ALIGN_TIMEOUT:
        frame = grab_window(info)
        err = steer_once(frame)
        if err is None:
            log("看不到路引图标，跳过校准直接起飞")
            break
        if abs(err) <= ALIGN_TOLERANCE:
            aligned = True
            log(f"已对齐（偏 {err:+.2f}）")
            break
        time.sleep(TURN_GAP)
    if not aligned and args.takeoff:
        log("校准超时，按当前朝向起飞")

    if args.takeoff and keys is not None:
        keys.takeoff()
        log("起飞指令已发")

    mode = "climb"
    deadline = time.time() + args.seconds
    last_press = last_shift = last_turn = 0.0
    last_stage_at = takeoff_at = time.time()
    last_report = 0.0
    seen_stage = False
    takeoffs = 1 if args.takeoff else 0
    presses = 0
    reason = "时间到"
    prev_dh: float | None = None
    recent_dh: list[float] = []
    good_samples = 0
    descend_started: float | None = None
    descend_gaveup = False

    def sane(new: float, prev: float | None) -> bool:
        if new > 120_000:
            return False
        return prev is None or abs(new - prev) <= max(1500.0, prev * 0.35)

    def smoothed(value: float) -> float:
        recent_dh.append(value)
        if len(recent_dh) > 3:
            recent_dh.pop(0)
        return sorted(recent_dh)[len(recent_dh) // 2]

    try:
        while time.time() < deadline:
            # 每轮都确认游戏在前台；不在就拉回来（否则截到的是别的窗口，
            # 坐标/段位会同时失效——2026-11-17 就是这么白跑一趟的）
            if ctypes.windll.user32.GetForegroundWindow() != info.hwnd:
                ensure_foreground(info.hwnd)
                if ctypes.windll.user32.GetForegroundWindow() != info.hwnd:
                    if now_logged := (time.time() - last_report > 2.0):
                        last_report = time.time()
                        log("游戏不在前台，等待切回（这段时间的按键不会生效）")
                    time.sleep(0.2)
                    continue
            frame = grab_window(info)
            info_stage = stage_reader.read(frame)
            coord = read_coords(frame)
            now = time.time()
            stage, seg = int(info_stage.stage), int(info_stage.seg)

            if stage != 0:
                seen_stage = True
                last_stage_at = now

            # ---- 转向：和坐标无关，必须每轮都做 ----
            if now - last_turn >= TURN_GAP:
                anchor = marker.anchor(frame)
                err = None if anchor is None else (anchor[0] - frame.shape[1] / 2.0) / (frame.shape[1] / 2.0)
                if keys is not None and not args.no_steer and err is not None:
                    degrees = turn_degrees(err)
                    if degrees:
                        keys.turn_key(turn_key_for(degrees), deg_to_ms(degrees))
                        last_turn = now

            dz = None
            dh = None
            if coord is not None:
                raw_dh = horizontal((coord.x, coord.y), (target["x"], target["y"]))
                if sane(raw_dh, prev_dh):
                    dh = smoothed(raw_dh)
                    prev_dh = dh
                    good_samples += 1
                    dz = height_gap_meters(coord, target)
                    if good_samples >= 5:
                        tracker.update(now, dh)

            text = (
                f"水平 {'?' if dh is None else round(dh)} · "
                f"高差 {'?' if dz is None else f'{dz:+.0f}'}米 · {stage}-{seg}段"
            )

            # ---- 坐标读不到：保住高度，别把整轮浪费掉 ----
            if coord is None or dh is None:
                if keys is not None and now - last_press >= BLIND_GAP and stage != 0:
                    keys.press("space", hold_ms=40)
                    last_press = now
                    presses += 1
                if now - last_report >= 2.0:
                    last_report = now
                    log(f"状态 {mode} · {text}（坐标丢失，盲按保持高度）")
                time.sleep(0.08)
                continue

            landed = seen_stage and now - last_stage_at > LANDED_GAP
            close_enough = tracker.start_dh is None or dh <= max(80.0, tracker.start_dh * 0.12)
            if landed and abs(dz) <= ARRIVED_ALT and close_enough:
                reason = f"落地到位（高差 {dz:+.0f} 米，水平 {dh:.0f}）"
                break

            if now - last_report >= 2.0:
                last_report = now
                log(f"状态 {mode} · {text} · 已按 {presses} 次")

            # ---- 该降落了？ ----
            if mode != "descend" and good_samples >= 5:
                if tracker.progress >= DESCEND_PROGRESS or (
                    tracker.progress > 0.3 and tracker.stalled(now)
                ):
                    mode = "descend"
                    descend_started = now
                    log(f"进入降落（进度 {tracker.progress:.0%}，{text}）")

            if mode == "descend" and not descend_gaveup:
                if descend_started and now - descend_started > DESCEND_TIMEOUT and abs(dz) > ARRIVED_ALT:
                    descend_gaveup = True
                    if keys is not None:
                        keys.key_up("w")
                    log(f"降落超时，松 W 落地（{text}）")

            if mode == "descend":
                if stage == 2 and seg == 5:
                    time.sleep(0.08)
                    continue
                if stage == 2 and seg == 4:
                    if keys and now - last_shift >= SHIFT_GAP:
                        keys.press("shift", hold_ms=40)
                        last_shift = now
                        log(f"T4 → Shift 切 T5 · {text}")
                    time.sleep(0.08)
                    continue
                if stage == 2:
                    if keys and now - last_press >= RECOVER_GAP:
                        keys.press("space", hold_ms=40)
                        last_press = now
                        presses += 1
                    time.sleep(0.08)
                    continue
                if stage == 1 and seg >= 3:
                    if keys and now - last_shift >= SHIFT_GAP:
                        keys.press("shift", hold_ms=40)
                        last_shift = now
                    time.sleep(0.08)
                    continue
                if keys and now - last_press >= JUMP_GAP:
                    keys.press("space", hold_ms=40)
                    last_press = now
                time.sleep(0.08)
                continue

            # ---- 爬升 ----
            if stage == 1:
                if seg >= 5:
                    if keys and now - last_shift >= SHIFT_GAP:
                        keys.press("shift", hold_ms=40)
                        last_shift = now
                        mode = "cruise"
                        log(f"三段到手 → 进二级 · {text}")
                    time.sleep(0.08)
                    continue
                if seg <= 2 or dz < args.climb_alt:
                    if keys and now - last_press >= (JUMP_GAP if seg <= 2 else CLIMB_GAP):
                        keys.press("space", hold_ms=40)
                        last_press = now
                        presses += 1
                    time.sleep(0.07)
                    continue
                time.sleep(0.08)
                continue

            # ---- 二级巡航：平飞滑翔，掉太多才补 ----
            if stage == 2:
                mode = "cruise"
                if dz < args.climb_alt - ALT_TOLERANCE:
                    if keys and now - last_press >= RECOVER_GAP:
                        keys.press("space", hold_ms=40)
                        last_press = now
                        presses += 1
                        log(f"掉高了，补一次 · {text}")
                    time.sleep(0.08)
                    continue
                time.sleep(0.08)
                continue

            # ---- 段位也读不到：按盲按节奏推进 ----
            if keys and now - last_press >= BLIND_GAP:
                keys.press("space", hold_ms=40)
                last_press = now
                presses += 1
            time.sleep(0.08)
    except KeyboardInterrupt:
        reason = "手动中断"
    finally:
        if keys is not None:
            keys.key_up("w")

    log(f"结束：{reason}（模式 {mode}，空格 {presses} 次）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
