"""以管理员身份跑示教采集（由计划任务 JX3-Flight-Record 触发）。

为什么必须提权：剑三是高完整性进程，普通进程调 GetAsyncKeyState 读不到
发往高完整性窗口的按键（UIPI 限制），录出来 keys 为空。用 pythonw 跑，
不弹控制台，避免抢游戏焦点；倒计时与开始/结束都用提示音。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def beep(freq: int, ms: int) -> None:
    try:
        import winsound

        winsound.Beep(freq, ms)
    except Exception:  # noqa: BLE001 - 没声不影响录制
        pass


def countdown(seconds: int) -> None:
    for _ in range(max(0, seconds)):
        beep(880, 90)
        time.sleep(1.0)
    beep(1320, 260)  # 开始


def _integrity() -> str:
    """当前进程的完整性级别（High 才能读高完整性游戏的按键）。"""
    import ctypes
    from ctypes import wintypes

    class SID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wintypes.DWORD)]

    class TOKEN_MANDATORY_LABEL(ctypes.Structure):
        _fields_ = [("Label", SID_AND_ATTRIBUTES)]

    adv = ctypes.windll.advapi32
    k32 = ctypes.windll.kernel32
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    adv.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    adv.OpenProcessToken.restype = wintypes.BOOL
    adv.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    adv.GetTokenInformation.restype = wintypes.BOOL
    handle = wintypes.HANDLE()
    if not adv.OpenProcessToken(k32.GetCurrentProcess(), 0x0008, ctypes.byref(handle)):
        return "unknown"
    size = wintypes.DWORD(0)
    adv.GetTokenInformation(handle, 25, None, 0, ctypes.byref(size))  # TokenIntegrityLevel
    if not size.value:
        return "unknown"
    buf = ctypes.create_string_buffer(size.value)
    if not adv.GetTokenInformation(handle, 25, buf, size, ctypes.byref(size)):
        return "unknown"
    tml = ctypes.cast(buf, ctypes.POINTER(TOKEN_MANDATORY_LABEL)).contents
    sid = tml.Label.Sid
    if not sid:
        return "unknown"
    count = ctypes.cast(sid + 1, ctypes.POINTER(ctypes.c_ubyte)).contents.value
    rid = ctypes.cast(
        sid + 8 + 4 * (count - 1), ctypes.POINTER(wintypes.DWORD)
    ).contents.value
    # SID 的最后一个子权威就是完整性 RID：0x1000 Low / 0x2000 Medium / 0x3000 High
    return {
        0x1000: "Low",
        0x2000: "Medium",
        0x3000: "High",
        0x4000: "System",
    }.get(rid, hex(rid))


def _game_windows() -> list[dict]:
    """诊断用：把游戏窗口的标题/最小化/可见状态列出来。"""
    try:
        import win32gui
    except Exception:  # noqa: BLE001
        return []
    hits: list[dict] = []

    def callback(hwnd: int, _extra: object) -> bool:
        title = win32gui.GetWindowText(hwnd)
        if title and ("剑网3" in title or "剑侠情缘" in title or "JX3Client" in title):
            hits.append(
                {
                    "title": title,
                    "minimized": bool(win32gui.IsIconic(hwnd)),
                    "visible": bool(win32gui.IsWindowVisible(hwnd)),
                }
            )
        return True

    win32gui.EnumWindows(callback, None)
    return hits


def _cue(kind: str = "start") -> None:
    """录制开始/结束的提示音。

    2026-11-25 踩坑：主人按自己数的倒计时起飞，比录制器真正开录早了约 3 秒，
    录下来的起点已经飞出去 60 尺。给他一个明确的听觉信号，就不用再猜。
    """
    # 优先用系统提示音（走声卡，能盖过游戏音），Beep 用的是主板蜂鸣器，
    # 很多机器根本没声或很轻。
    try:
        import winsound

        alias = "SystemExclamation" if kind == "start" else "SystemHand"
        winsound.PlaySound(alias, winsound.SND_ALIAS | winsound.SND_ASYNC)
    except Exception:  # noqa: BLE001 - 没声音也不能影响录制
        pass
    try:
        import winsound

        if kind == "start":
            winsound.Beep(1568, 260)
        else:
            winsound.Beep(784, 320)
    except Exception:  # noqa: BLE001
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=30.0)
    parser.add_argument("--countdown", type=int, default=6)
    parser.add_argument("--fps", type=float, default=0.0)
    parser.add_argument("--out", default="")
    parser.add_argument("--quest", action="store_true", help="同时记录路引距离（quest.jsonl）")
    parser.add_argument("--fast", action="store_true", help="抓屏与 OCR 分线程，目标 10fps")
    parser.add_argument("--quest-every", type=int, default=6, help="每几帧读一次路引距离")
    parser.add_argument("--strip-every", type=int, default=1, help="每几帧写一张条带")
    parser.add_argument("--split-chain", action="store_true", help="自动切链：阶段字出现开一条、落地停一条")
    parser.add_argument("--wait-window", type=int, default=0, help="等游戏窗口出现的秒数")
    args = parser.parse_args(argv)

    # 剑三的 PrintWindow 拿不到画面，auto 模式会先试一次再退回屏幕抓取（每次多 100ms+）
    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")

    from jx3auto.core.capture import grab_window
    from jx3auto.core.config import load_config
    from jx3auto.core.window import find_window
    from jx3auto.features.flight.coords import read_coords
    from jx3auto.features.flight.keys import FastKeySource
    from jx3auto.features.flight.recorder import FlightRecorder

    cfg = load_config(ROOT / "config.yaml").get("flight", {}) or {}
    fps = float(args.fps or cfg.get("fps") or 10.0)
    strip = int(cfg.get("strip_height") or 200)

    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_dir = ROOT / "debug" / "runs" / f"{stamp}_flight"
    run_dir.mkdir(parents=True, exist_ok=True)
    result_path = run_dir / "result.json"

    def finish(payload: dict) -> int:
        payload["integrity"] = _integrity()
        payload["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        result_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        return 0 if payload.get("ok") else 2

    # 游戏被最小化 / 正在切图时窗口枚举不到，先等它出现（最多 wait_window 秒）
    deadline = time.time() + max(0, args.wait_window)
    info = None
    while True:
        try:
            info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
            break
        except Exception as error:  # noqa: BLE001
            if time.time() >= deadline:
                return finish(
                    {
                        "ok": False,
                        "error": f"没找到游戏窗口: {str(error).splitlines()[0]}",
                        "windows": _game_windows(),
                    }
                )
            time.sleep(1.0)
    beep(1320, 200)

    if (info.width, info.height) != (2560, 1351):
        return finish({"ok": False, "error": f"分辨率不是 2560x1351: {info.width}x{info.height}"})

    out = Path(args.out) if args.out else ROOT / "data" / "flights" / stamp
    keys = FastKeySource()
    keys.start()
    extra_sources = {}
    if args.quest:
        from jx3auto.features.flight.quest import MarkerDistanceReader

        marker = MarkerDistanceReader(ROOT / "templates" / "flight" / "quest" / "marker.png")

        def _read_quest(frame):
            distance, box = marker.read(frame)
            if distance is None:
                return None
            # 把图标位置也记下来，方便事后改进检测（哪些帧读到了、图标在哪、多大）
            return {"distance": distance, "box": list(box) if box else None}

        extra_sources["quest"] = _read_quest

    recorder = FlightRecorder(
        frame_fn=lambda: grab_window(info),
        key_events=lambda: keys.poll(),
        coord_fn=read_coords,
        fps=fps,
        strip_height=strip,
        extra_sources=extra_sources,
    )

    countdown(args.countdown)
    _cue("start")   # 录制真正开始：这时候才开始动

    if args.split_chain:
        return _record_chains(args, info, recorder, out, fps, strip, finish, extra_sources)

    if args.fast:
        from jx3auto.features.flight.fast_record import FastRecorder

        # 坐标读取器始终创建：配置里没有写死 region 时它自己检测并锁框
        # （2026-11-24 踩坑：以前只在配了 region 时才创建，结果录制里 coords 全是 0）
        from jx3auto.features.flight.coord_screen import ScreenCoordReader

        section = cfg.get("coord_screen") or {}
        coord_reader = ScreenCoordReader(
            tuple(section["region"]) if section.get("region") else None,
            regions=[tuple(r) for r in (section.get("regions") or [])],
            scale=float(section.get("scale", 2.0)),
        )
        # 开录前先预热一次，把识别框锁定好（检测要 1~2 秒，别让它落在录制窗口里）
        warm = coord_reader.read(grab_window(info))
        print(f"坐标读取器预热：{'锁定成功 ' + str(warm) if warm else '没锁定（录制中会继续重试）'}",
              flush=True)
        quest_reader = None
        if args.quest:
            from jx3auto.features.flight.quest import MarkerDistanceReader

            quest_reader = MarkerDistanceReader(ROOT / "templates" / "flight" / "quest" / "marker.png")

        fast = FastRecorder(
            out,
            frame_fn=lambda: grab_window(info),
            key_events=lambda: keys.poll(),
            fps=fps,
            strip_height=strip,
            strip_every=args.strip_every,
            coord_reader=coord_reader,
            quest_reader=quest_reader,
            quest_every=args.quest_every,
        )
        fast.start()
        meta = fast.run_for(args.seconds)
        beep(660, 200)
        _cue("stop")
        ok = meta["frames"] > 0 and meta["coords"] > 0
        return finish(
            {
                "ok": ok,
                "episode": str(out),
                "meta": meta,
                "mode": "fast",
                "hint": "" if ok else "没采到坐标，检查游戏是否在前台且坐标显示开着",
            }
        )

    # pythonw 下没有 stdout，出问题看不到任何东西，所以关键节点写一份 trace
    trace = run_dir / "trace.log"

    def _trace(msg: str) -> None:
        try:
            with trace.open("a", encoding="utf-8") as fh:
                fh.write(f"{time.time():.3f} {msg}\n")
        except Exception:  # noqa: BLE001
            pass

    _trace("before start")
    recorder.start(out)
    _trace("after start")
    try:
        meta = recorder.run_for(args.seconds)
    except Exception as error:  # noqa: BLE001
        _trace(f"run_for raised: {error}")
        meta = recorder.stop()
        return finish({"ok": False, "error": f"采集中断: {error}", "episode": str(out), "meta": meta})
    _trace(f"after run_for frames={meta.get('frames')}")
    beep(660, 200)

    key_rows = (out / "keys.jsonl").read_text(encoding="utf-8").splitlines() if (out / "keys.jsonl").exists() else []
    coord_rows = (
        (out / "coords.jsonl").read_text(encoding="utf-8").splitlines()
        if (out / "coords.jsonl").exists()
        else []
    )
    ok = bool(key_rows) and bool(coord_rows) and not meta.get("invalid")
    return finish(
        {
            "ok": ok,
            "episode": str(out),
            "meta": meta,
            "keys": len(key_rows),
            "coords": len(coord_rows),
            "hint": "" if ok else ("没有按键：确认游戏在前台且用的是真实键盘" if not key_rows else "数据不完整"),
        }
    )


def _record_chains(args, info, template_recorder, base: Path, fps: float, strip: int, finish, extra_sources=None) -> int:
    """自动切链：阶段字出现开一条，落地停一条，每条单独一个 episode。

    这样「水平距离 / 高度下降」才对得上（滑翔比要拿单条链来估）。
    """
    from collections import deque

    from jx3auto.core.capture import grab_window
    from jx3auto.features.flight.chain import ChainSplitter
    from jx3auto.features.flight.recorder import FlightRecorder
    from jx3auto.features.flight.stage import StageReader

    reader = StageReader(Path("templates/flight/stage"), region=(1140, 392, 1560, 445), allow_ocr=True, ocr_scale=6.0)
    splitter = ChainSplitter()
    preroll = max(1, int(fps * 1.0))
    buffer: deque = deque(maxlen=preroll)
    period = 1.0 / fps
    deadline = time.time() + args.seconds
    episodes: list[dict] = []
    active = None
    base.mkdir(parents=True, exist_ok=True)

    def summary(rec, path: Path) -> dict:
        return {
            "episode": str(path),
            "frames": rec.frames,
            "keys": len((path / "keys.jsonl").read_text(encoding="utf-8").splitlines()) if (path / "keys.jsonl").exists() else 0,
            "coords": len((path / "coords.jsonl").read_text(encoding="utf-8").splitlines()) if (path / "coords.jsonl").exists() else 0,
        }

    while time.time() < deadline:
        started = time.time()
        frame = grab_window(info)
        now = time.time()
        action = splitter.update(int(reader.read(frame).stage), now)

        if action == "start":
            path = base / f"chain{splitter.count:02d}"
            recorder = FlightRecorder(
                frame_fn=lambda: grab_window(info), key_events=lambda: [], coord_fn=lambda: None,
                fps=fps, strip_height=strip, extra_sources=extra_sources,
            )
            recorder.start(path)
            # 把起飞前的 1 秒也补进来，链首才完整
            for buffered_frame, buffered_ts in buffer:
                recorder.append_frame(buffered_frame, buffered_ts)
            recorder.append_frame(frame, now, with_events=True)
            active = (recorder, path)
        elif action == "continue" and active is not None:
            active[0].append_frame(frame, now, with_events=True)
        elif action == "end" and active is not None:
            recorder, path = active
            recorder.stop()
            episodes.append(summary(recorder, path))
            active = None
            buffer.clear()
        else:
            buffer.append((frame, now))

        remain = period - (time.time() - started)
        if remain > 0:
            time.sleep(remain)

    if active is not None:
        recorder, path = active
        recorder.stop()
        episodes.append(summary(recorder, path))

    beep(660, 200)
    ok = any(ep["keys"] and ep["coords"] for ep in episodes)
    return finish(
        {
            "ok": ok,
            "mode": "split-chain",
            "chains": len(episodes),
            "episodes": episodes,
            "hint": "" if ok else "没抓到完整的链（阶段字没出现或没按键）",
        }
    )


if __name__ == "__main__":
    sys.exit(main())





