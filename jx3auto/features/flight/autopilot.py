"""大轻功执行器：OCR 认状态 + 间隔表计时 + 按完校验。

为什么不用神经网络认状态：2026-11-11 的实验里，320×180 的缩略图上阶段字只有
40×7 像素，CNN 的 stage_acc 0.716 反而低于「永远猜二级」的 0.793 基线。
阶段字本来就在固定位置、原分辨率条带里有，直接读字更准也更可解释。

离线复放（不碰游戏）：
    python -m jx3auto.features.flight.autopilot --replay data/flights/20261110-222334

实机（需要管理员 + 游戏前台，默认 dry-run 只打印不按键）：
    python -m jx3auto.features.flight.autopilot --live
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from jx3auto.features.flight.policy import DEFAULT_TABLE, wait_time

MIN_WAIT = 1.2
MAX_WAIT = 1.6
VERIFY_WINDOW = 0.6  # 按下后多久内应该看到段位前进
MAX_RETRY = 2


class Autopilot:
    """纯逻辑：给状态和时间，决定按不按。便于离线复放和单元测试。"""

    def __init__(
        self,
        table: dict,
        *,
        min_wait: float = MIN_WAIT,
        max_wait: float = MAX_WAIT,
        allow_retry: bool = True,
    ) -> None:
        self.table = table
        self.min_wait = min_wait
        self.max_wait = max_wait
        # 复放时不能真按键，段位不会因为我们的按键而前进，重按逻辑只会制造假按键
        self.allow_retry = allow_retry
        self.reset()

    def reset(self) -> None:
        self.last_press: float | None = None
        self.pending_since: float | None = None  # 按下后等段位变化的时间点
        self.retries = 0
        self.presses: list[float] = []
        self.state: tuple[int, int] = (0, 0)

    def update(self, stage: int, seg: int, now: float) -> str:
        """返回 'press' / 'wait' / 'retry' / 'idle' / 'landed'。"""
        previous = self.state
        self.state = (stage, seg)

        if stage == 0:
            return "landed" if previous[0] != 0 else "idle"

        # 段位/层级变了 → 上一次按键生效，清掉校验状态
        if previous != (stage, seg):
            self.pending_since = None
            self.retries = 0

        # 按了但段位没前进 → 重按（有上限，防止狂按）
        if self.pending_since is not None:
            if now - self.pending_since <= VERIFY_WINDOW:
                return "wait"
            if self.allow_retry and self.retries < MAX_RETRY:
                self.retries += 1
                return "retry"
            self.pending_since = None
            self.retries = 0

        if self.last_press is None:
            wait = max(self.min_wait, wait_time(self.table, stage, seg))
        else:
            wait = min(self.max_wait, max(self.min_wait, wait_time(self.table, stage, seg)))
            if now - self.last_press < wait:
                return "wait"

        return "press"

    def on_press(self, now: float) -> None:
        self.last_press = now
        self.pending_since = now
        self.presses.append(now)


def states_of(episode: Path) -> list[tuple[float, int, int]]:
    """把一集条带逐帧读成 (时间, 层级, 段位)；OCR 慢，所以只读一次、缓存到内存。"""
    import cv2
    import numpy as np

    from jx3auto.features.flight.stage import StageReader

    episode = Path(episode)
    cached = _STATE_CACHE.get(episode)
    if cached is not None:
        return cached

    meta = json.loads((episode / "meta.json").read_text(encoding="utf-8"))
    fps = float(meta.get("fps") or 10.0)
    strips = sorted((episode / "strips").glob("*.jpg"))
    reader = StageReader(Path("templates/flight/stage"), region=(1140, 392, 1560, 445), allow_ocr=True, ocr_scale=6.0)

    states: list[tuple[float, int, int]] = []
    for index, path in enumerate(strips, start=1):
        frame = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            continue
        info = reader.read(frame)
        states.append(((index - 1) / fps, int(info.stage), int(info.seg)))
    _STATE_CACHE[episode] = states
    return states


def real_presses(episode: Path) -> list[float]:
    events_path = Path(episode) / "events.json"
    if not events_path.exists():
        return []
    events = json.loads(events_path.read_text(encoding="utf-8"))
    return [float(k["t"]) for k in events.get("keys", []) if k.get("down")]


_STATE_CACHE: dict[Path, list[tuple[float, int, int]]] = {}


def replay(
    episode: Path,
    table: dict,
    *,
    verbose: bool = True,
    min_wait: float = MIN_WAIT,
    max_wait: float = MAX_WAIT,
) -> dict:
    """在录好的条带上复放：看策略会什么时候按，和真人差多少。"""
    episode = Path(episode)
    states = states_of(episode)
    real = real_presses(episode)

    auto = Autopilot(table, min_wait=min_wait, max_wait=max_wait, allow_retry=False)
    retries = 0
    for t, stage, seg in states:
        action = auto.update(stage, seg, t)
        if action in ("press", "retry"):
            if action == "retry":
                retries += 1
            auto.on_press(t)

    def nearest(t: float, pool: list[float]) -> float:
        return min((abs(t - r) for r in pool), default=float("inf"))

    matched = [(p, nearest(p, real)) for p in auto.presses]
    errors = [d for _p, d in matched if d <= 0.6]
    covered = [r for r in real if nearest(r, auto.presses) <= 0.6]

    summary = {
        "episode": episode.name,
        "frames": len(states),
        "planned_presses": len(auto.presses),
        "real_presses": len(real),
        "matched": len(errors),
        "retries": retries,
        "mean_err": round(sum(errors) / len(errors), 3) if errors else None,
        "coverage": round(len(covered) / len(real), 3) if real else None,
    }
    if verbose:
        print(summary)
        if errors:
            print("匹配误差(秒):", [round(e, 2) for e in sorted(errors)[:12]])
    return summary


def live(table: dict, *, dry_run: bool = True, seconds: float = 60.0, fps: float = 8.0) -> dict:
    """实机：截屏 → 认状态 → 决定按不按 → （可选）按 PS/2 空格。"""
    import os

    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import find_window
    from jx3auto.features.flight.stage import StageReader

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")

    try:
        info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    except Exception as error:  # noqa: BLE001
        print(f"没找到游戏窗口：{str(error).splitlines()[0]}")
        return {"ok": False, "error": "no window"}
    if (info.width, info.height) != (2560, 1351):
        print(f"⚠ 分辨率 {info.width}x{info.height}，不是 2560x1351，状态区域可能对不上")

    keyboard = None
    if not dry_run:
        from jx3auto.core.ps2 import Ps2Keyboard

        keyboard = Ps2Keyboard()
        if not keyboard.open():
            print("PS/2 键盘打不开（需要管理员权限）")
            return {"ok": False, "error": "ps2 unavailable"}
        keyboard.key_down("w")  # 大轻功要一直按住 W

    reader = StageReader(Path("templates/flight/stage"), region=(1140, 392, 1560, 445), allow_ocr=True, ocr_scale=6.0)
    auto = Autopilot(table)
    period = 1.0 / fps
    deadline = time.time() + seconds
    stamp = time.strftime("%Y%m%d-%H%M%S")
    log_dir = Path("debug") / "runs" / f"{stamp}_autopilot"
    log_dir.mkdir(parents=True, exist_ok=True)

    counts = {"press": 0, "retry": 0, "frames": 0}
    try:
        with (log_dir / "decisions.jsonl").open("w", encoding="utf-8", newline="\n") as log:
            while time.time() < deadline:
                started = time.time()
                frame = grab_window(info)
                info_state = reader.read(frame)
                now = time.time() - (deadline - seconds)
                action = auto.update(int(info_state.stage), int(info_state.seg), now)
                if action in ("press", "retry"):
                    counts["press" if action == "press" else "retry"] += 1
                    if keyboard is not None:
                        keyboard.press("space", hold_ms=40)
                        auto.on_press(now)
                    elif action == "press":
                        auto.on_press(now)
                counts["frames"] += 1
                log.write(
                    json.dumps(
                        {"t": round(now, 3), "stage": int(info_state.stage), "seg": int(info_state.seg),
                         "action": action, "dry_run": dry_run},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                remain = period - (time.time() - started)
                if remain > 0:
                    time.sleep(remain)
    except KeyboardInterrupt:
        print("手动中断")
    finally:
        if keyboard is not None:
            try:
                keyboard.key_up("w")
                keyboard.close()
            except Exception:  # noqa: BLE001
                pass

    print({**counts, "seconds": round(seconds, 1), "dry_run": dry_run, "log": str(log_dir)})
    return {"ok": True, **counts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="大轻功执行器（离线复放 / 实机）")
    parser.add_argument("--table", default=str(DEFAULT_TABLE))
    parser.add_argument("--replay", default=None, help="复放某一集（目录）")
    parser.add_argument("--all", action="store_true", help="复放 data/flights 下全部")
    parser.add_argument("--live", action="store_true", help="实机运行")
    parser.add_argument("--go", action="store_true", help="实机时真的按键（不加就只打印）")
    parser.add_argument("--data", default="data/flights")
    parser.add_argument("--seconds", type=float, default=60.0)
    args = parser.parse_args(argv)

    table = json.loads(Path(args.table).read_text(encoding="utf-8"))

    if args.replay:
        replay(Path(args.replay), table)
        return 0
    if args.all:
        episodes = sorted(p for p in Path(args.data).glob("*") if (p / "strips").is_dir())
        totals = {"planned_presses": 0, "real_presses": 0, "matched": 0}
        errs: list[float] = []
        for ep in episodes:
            summary = replay(ep, table, verbose=False)
            totals["planned_presses"] += summary["planned_presses"]
            totals["real_presses"] += summary["real_presses"]
            totals["matched"] += summary["matched"]
            if summary["mean_err"] is not None:
                errs.append(summary["mean_err"])
        print({**totals, "episodes": len(episodes), "avg_mean_err": round(sum(errs) / len(errs), 3) if errs else None})
        return 0
    if args.live:
        result = live(table, dry_run=not args.go, seconds=args.seconds)
        return 0 if result.get("ok") else 1

    print("用 --replay <集> / --all 做离线校验；--live [--go] 实机跑。")
    return 1


if __name__ == "__main__":
    sys.exit(main())



