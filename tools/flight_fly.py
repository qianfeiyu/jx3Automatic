"""按「大轻功机制」真飞（v2）：平飞段滑翔不按键，接近目标先降落再说到达。

v1 的两个教训（2026-11-17 实飞）：
  ① 二级里每隔 0.95s 按空格 → 老是触发「大提升」，越飞越高、飞过头；
     正确做法是到了平飞段(T3)就**松手滑翔**（平飞缓降），只有掉出 T3 才补按。
  ② 「到目标」按水平距离判断 → 人还在高空就算到了。
     正确做法：接近目标先 Shift 降落，落地了才算到。

用法：
    python tools/flight_fly.py --go --takeoff --seconds 90
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.coords import read_coords  # noqa: E402
from jx3auto.features.flight.keyclient import KeyClient  # noqa: E402
from jx3auto.features.flight.quest import MarkerDistanceReader  # noqa: E402
from jx3auto.features.flight.stage import StageReader  # noqa: E402

ARRIVE = 50          # 水平到这个距离算“到点上方”
DESCEND_AT = 250     # 二级里到这个距离就开始降落
DESCEND_NEAR = 620   # 进到这个距离就要盯着“是不是不再靠近了”（路引可能是三维距离）
NO_PROGRESS = 22     # 4 秒内没有靠近这么多尺，就认为已经到头顶了
JUMP_GAP = 0.40      # 起跳/纵跃
CLIMB_GAP = 0.50     # 一级爬升
RECOVER_GAP = 0.60   # 从平飞掉出去时补按
SHIFT_GAP = 1.30     # 两次 Shift 之间至少隔这么久
LANDED_GAP = 1.2     # 段位消失多久算落地


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=90.0)
    parser.add_argument("--go", action="store_true")
    parser.add_argument("--takeoff", action="store_true")
    parser.add_argument("--descend-at", type=float, default=DESCEND_AT)
    args = parser.parse_args()

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    time.sleep(0.6)

    marker = MarkerDistanceReader(ROOT / "templates" / "flight" / "quest" / "marker.png")
    stage_reader = StageReader(
        ROOT / "templates" / "flight" / "stage",
        region=(1140, 392, 1560, 445),
        allow_ocr=True,
        ocr_scale=6.0,
    )
    keys = KeyClient() if args.go else None

    def log(msg: str) -> None:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

    if args.takeoff and keys is not None:
        keys.takeoff()
        log("起飞指令已发（双击 W + 按住 W + 两次空格）")

    mode = "climb"          # climb → cruise → descend
    deadline = time.time() + args.seconds
    last_press = 0.0
    last_shift = 0.0
    last_stage_at = time.time()
    seen_stage = False
    takeoffs = 1 if args.takeoff else 0
    presses = 0
    gliding_since = 0.0
    history: list[tuple[float, float]] = []
    reason = "时间到"

    try:
        while time.time() < deadline:
            frame = grab_window(info)
            distance, _box = marker.read(frame)
            info_stage = stage_reader.read(frame)
            coord = read_coords(frame)
            now = time.time()
            stage, seg = int(info_stage.stage), int(info_stage.seg)
            dist_text = "?" if distance is None else round(distance)
            height_text = "?" if coord is None else f"{coord.z / 1000:.0f}米"

            if stage != 0:
                seen_stage = True
                last_stage_at = now
            elif seen_stage and now - last_stage_at > LANDED_GAP:
                # 落地了
                if mode == "descend" or (distance is not None and distance <= ARRIVE * 2):
                    reason = f"已降落（距目标 {dist_text} 尺）"
                else:
                    if takeoffs < 4 and keys is not None:
                        keys.takeoff()
                        takeoffs += 1
                        presses = 0
                        last_press = 0.0
                        mode = "climb"
                        log(f"掉下来了，重新起飞（第 {takeoffs} 次）")
                        last_stage_at = now
                        time.sleep(0.4)
                        continue
                    reason = "连续落地，放弃"
                break

            if not seen_stage:
                time.sleep(0.1)
                continue

            # --- 降落优先：接近目标就直接切鹤意五段(T5)大幅降落 -------------
            # 路引很可能是「三维距离」：人在目标正上方 60 米时它仍显示 ~200 尺，
            # 所以不能只看「距离够小」，还要看「有没有在靠近」。
            if distance is not None:
                history.append((now, distance))
                while history and now - history[0][0] > 4.0:
                    history.pop(0)
            stalled = (
                distance is not None
                and distance <= DESCEND_NEAR
                and len(history) >= 6
                and history[0][1] - distance < NO_PROGRESS
                and now - history[0][0] >= 3.0
            )
            if (
                distance is not None
                and (distance <= args.descend_at or stalled)
                and mode != "descend"
            ):
                mode = "descend"
                # 注意：绝对不能松 W —— 松 W 是「退出大轻功」，人会直接掉下去
                why = "距离够近" if distance <= args.descend_at else "不再靠近(已到头顶)"
                log(f"进入降落（{why}，距目标 {dist_text} 尺，高度 {height_text}）")

            if mode == "descend":
                if stage == 2:
                    if seg == 5:
                        # 已经在 T5：保持 W，让大幅降落自己落下去
                        time.sleep(0.08)
                        continue
                    if seg == 4:
                        # 二级只有 T4 按 Shift 才能进 T5，其他段按了没用
                        if keys is not None and now - last_shift >= SHIFT_GAP:
                            keys.press("shift", hold_ms=40)
                            last_shift = now
                            log(f"T4 → Shift 切鹤意五段 · 距目标 {dist_text} 尺")
                        time.sleep(0.08)
                        continue
                    # T1/T2/T3：按空格往 T4 走（循环 T1→T2→T3→T4）
                    if keys is not None and now - last_press >= RECOVER_GAP:
                        keys.press("space", hold_ms=40)
                        last_press = now
                        log(f"推向 T4 空格 · 二级{seg}段 · 距目标 {dist_text} 尺")
                    time.sleep(0.08)
                    continue
                if stage == 1:
                    if seg >= 3:
                        # 一级三四五段按 Shift 进二级（进 T1），之后继续往 T4 走
                        if keys is not None and now - last_shift >= SHIFT_GAP:
                            keys.press("shift", hold_ms=40)
                            last_shift = now
                            log(f"一级{seg}段 → Shift 进二级 · 距目标 {dist_text} 尺")
                        time.sleep(0.08)
                        continue
                    # 还在地面/起跳：先空格把一级推起来
                    if keys is not None and now - last_press >= JUMP_GAP:
                        keys.press("space", hold_ms=40)
                        last_press = now
                        log(f"降落中重新起跳 · 距目标 {dist_text} 尺 · 一级{seg}段")
                    time.sleep(0.08)
                    continue
                time.sleep(0.1)
                continue

            # --- 爬升 ---------------------------------------------------
            if stage == 1:
                mode = "climb"
                if seg >= 5:
                    if keys is not None and now - last_shift >= SHIFT_GAP:
                        keys.press("shift", hold_ms=40)
                        last_shift = now
                        mode = "cruise"
                        log(f"三段到手 → Shift 进二级（距目标 {dist_text} 尺）")
                    time.sleep(0.08)
                    continue
                gap = JUMP_GAP if seg <= 2 else CLIMB_GAP
                if now - last_press >= gap:
                    if keys is not None:
                        keys.press("space", hold_ms=40)
                    presses += 1
                    last_press = now
                    log(f"爬升 空格#{presses} · 一级{seg}段 · 距目标 {dist_text} 尺")
                time.sleep(0.06)
                continue

            # --- 二级：进入平飞就滑翔，别再按空格（按了就大提升、越飞越高）---
            if stage == 2:
                if seg == 3:  # T3 平飞：缓降滑翔
                    if mode != "cruise" or gliding_since == 0.0:
                        gliding_since = now
                        log(f"进入平飞，松手滑翔 · 距目标 {dist_text} 尺")
                    mode = "cruise"
                    time.sleep(0.08)
                    continue
                gliding_since = 0.0
                # 不在 T3：补按一次回到平飞附近的循环里
                if now - last_press >= RECOVER_GAP:
                    if keys is not None:
                        keys.press("space", hold_ms=40)
                    presses += 1
                    last_press = now
                    log(f"补按回平飞 空格#{presses} · 二级{seg}段 · 距目标 {dist_text} 尺")
                time.sleep(0.06)
                continue

            time.sleep(0.08)
    except KeyboardInterrupt:
        reason = "手动中断"
    finally:
        if keys is not None:
            keys.key_up("w")

    log(f"结束：{reason}（模式 {mode}，按空格 {presses} 次，起飞 {takeoffs} 次）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
