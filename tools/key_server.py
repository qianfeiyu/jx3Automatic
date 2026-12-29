"""常驻按键服务：只提权一次，之后靠文件收指令。

为什么要这样：每起一次提权进程，UAC 就会把游戏窗口挤成窗口化、焦点跑掉，
接着发出去的按键（比如双击 W）就被系统吃掉。实测主人双击 W 没反应就是这个原因。

用法：
  1. 提权跑一次：python tools/key_server.py --seconds 3600
  2. 之后别的工具/脚本只要往 debug/key_cmd.jsonl 追加一行 {"key":"space"} 即可
  3. 每次执行前都会先把游戏窗口拉到前台，执行结果写到 debug/key_server.log
"""

from __future__ import annotations

import argparse
import ctypes
import json
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CMD = ROOT / "debug" / "key_cmd.jsonl"
LOG = ROOT / "debug" / "key_server.log"
HEARTBEAT = ROOT / "debug" / "key_play_heartbeat"


def log(message: str) -> None:
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"{time.time():.3f} {message}\n")


def _try_release(keyboard) -> None:
    """出错兜底：尽量把可能按住的键松开（PS/2 卡死时这些也会失败，吞掉）。"""
    for key in ("w", "a", "s", "d", "space", "shift"):
        try:
            keyboard.key_up(key)
        except Exception:  # noqa: BLE001
            break




def _wait_until(target: float, poll=None) -> None:
    """等到 perf_counter 的 target 时刻，精度约 1ms。

    Windows 上 time.sleep 的粒度约 15ms，而大轻功起手的「双击 W」是
    95ms 按住 + 100ms 间隔这种紧凑时序——抖动一大，游戏就把两下当成两次
    独立按键、不进大轻功（2026-12-07 实测：录制时能飞，回放时被吞）。
    做法：最后 15ms 不用 sleep、改自旋等待，把精度拉回来。

    poll：可选的轮询回调（每 ~15ms 调一次）。用于在等待下一个事件的空档里
    也检查注入文件——纠偏键写入后立刻执行，而不是等到下一个事件才被读到
    （2026-12-14 实测：注入晚 1.5~2 秒才执行，那时已开始滑翔、转向无效）。
    """
    while True:
        if poll is not None:
            poll()
        left = target - time.perf_counter()
        if left <= 0:
            return
        if left > 0.030:
            time.sleep(0.015)
        elif left > 0.015:
            time.sleep(left - 0.010)


def _play_timeline(keyboard, events, *, seg_from=0.0, seg_to=None, allow_inject=False):
    """原子回放一段按键时间线 [seg_from, seg_to)。

    play（整条）与 play_range（分段）共用这一套循环：按毫秒定时按键、运行中注入
    纠偏（只在整条回放时）、支持取消。分两条命令是历史原因，逻辑本是一份。

    返回补松的键数。

    2026-12-30：回放线程在双击 W 附近多次迟到 0.1~0.6 秒，trace 抓到
    hb_slow dur=0.124（写心跳文件）和 read_slow dur=0.036（读注入文件）——
    文件 I/O 偶尔阻塞在关键时序上，把双击 W 的节奏打乱、大轻功起不来。
    所以：心跳改由后台线程写，trace 先攒内存、回放结束再一次性落盘，
    主循环里不再做任何写文件操作。
    """
    base = time.perf_counter()
    trace_path = ROOT / "debug" / "key_play_trace.log"
    trace_lines: list[str] = []
    deferred_logs: list[str] = []

    def emit(message: str) -> None:
        trace_lines.append(f"{time.time():.3f} {message}")

    emit(
        f"play_start base={base:.4f} events={len(events)} "
        f"seg_from={seg_from:.3f} seg_to={seg_to} inject={allow_inject}"
    )
    # 回放起点时刻（epoch 秒）写给客户端：客户端一直用自己发命令前后的 time.time()
    # 当 elapsed，可服务端要先 ensure_foreground + sleep(0.15) 才真正开始放，
    # 两者差 0.3~1 秒 → 纠偏判断的 elapsed / 「距下次纵跃」全都错位。
    try:
        (ROOT / "debug" / "key_play_clock").write_text(f"{time.time():.3f}", encoding="ascii")
    except OSError:
        pass
    pressed: set[str] = set()
    cancel_path = ROOT / "debug" / "key_cancel"
    inject_path = ROOT / "debug" / "key_inject.jsonl"
    inject_offset = 0
    poll_last = 0.0

    hb_stop = threading.Event()

    def heartbeat_loop() -> None:
        """回放心跳：客户端据此发现按键服务已崩溃。放到后台线程，别占回放线程。"""
        while not hb_stop.is_set():
            try:
                HEARTBEAT.write_text(f"{time.time():.3f}", encoding="ascii")
            except OSError:
                pass
            hb_stop.wait(1.0)

    hb_thread = threading.Thread(target=heartbeat_loop, daemon=True)
    hb_thread.start()

    def poll_injects() -> None:
        """运行中注入：客户端往 key_inject.jsonl 追加 {"key":"[","hold_ms":28}，
        服务端读到就按——事件间隙也轮询，不只是事件循环里读一次。

        2026-12-30：限到 30ms 一次，先 stat 看文件大小变了才读。"""
        nonlocal inject_offset, poll_last
        now_perf = time.perf_counter()
        if now_perf - poll_last < 0.03:
            return
        poll_last = now_perf
        if not allow_inject:
            return
        t_stat = time.perf_counter()
        try:
            size = inject_path.stat().st_size
        except OSError:
            return
        stat_dur = time.perf_counter() - t_stat
        if stat_dur > 0.02:
            emit(f"stat_slow dur={stat_dur:.3f}")
        if size <= inject_offset:
            return
        t_read = time.perf_counter()
        try:
            text = inject_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return
        read_dur = time.perf_counter() - t_read
        if read_dur > 0.02:
            emit(f"read_slow dur={read_dur:.3f}")
        if len(text) > inject_offset:
            for line in text[inject_offset:].splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    cmd = json.loads(line)
                except json.JSONDecodeError:
                    continue
                ikey = str(cmd.get("key", ""))
                if ikey:
                    t0 = time.perf_counter()
                    keyboard.press(ikey, hold_ms=int(cmd.get("hold_ms", 30)))
                    t1 = time.perf_counter()
                    deferred_logs.append(f"inject press {ikey}")
                    emit(
                        f"inject key={ikey} hold_ms={cmd.get('hold_ms', 30)} "
                        f"at={t0 - base:+.3f} dur={t1 - t0:.3f}"
                    )
            inject_offset = len(text)

    result = 0
    try:
        for event in events:
            poll_injects()
            # 允许中途取消：客户端中止回放时写 key_cancel，否则 play 会把剩下几十秒
            # 的按键全部按完（release_all 还排在它后面）。
            if cancel_path.exists():
                try:
                    cancel_path.unlink()
                except OSError:
                    pass
                deferred_logs.append("play cancelled")
                break
            try:
                dt = float(event.get("dt", 0.0))
            except (TypeError, ValueError):
                continue
            if dt < seg_from:
                continue
            if seg_to is not None and dt >= seg_to:
                break
            scheduled = base + dt - seg_from
            _wait_until(scheduled, poll=poll_injects)
            actually = time.perf_counter()
            if actually - scheduled > 0.05:
                # 2026-12-30：回放线程被抢时迟到 0.1~0.6 秒，双击 W 的节奏会被打乱；
                # 迟到就把后续整条时间线顺延同样时长，相对时序不变。
                base += actually - scheduled
                emit(f"rebase dt={dt:.3f} late={actually - scheduled:+.3f}")
            key = str(event.get("key", ""))
            if not key:
                continue
            is_down = bool(event.get("down", True))
            sent_at = time.perf_counter()
            if is_down:
                keyboard.key_down(key)
                pressed.add(key)
            else:
                keyboard.key_up(key)
                pressed.discard(key)
            emit(f"ev dt={dt:.3f} late={sent_at - scheduled:+.3f} key={key} down={is_down}")
        for key in sorted(pressed):
            keyboard.key_up(key)
        result = len(pressed)
    finally:
        hb_stop.set()
        hb_thread.join(timeout=0.3)
        try:
            with trace_path.open("a", encoding="utf-8") as handle:
                for line in trace_lines:
                    handle.write(line + "\n")
        except OSError:
            pass
        for message in deferred_logs:
            log(message)
    return result

def main() -> int:
    try:
        # 回放线程要当关键线程：设为高优先级 + 1ms 定时器，别被客户端的 OCR 抢走
        kernel32 = ctypes.windll.kernel32
        kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), 0x00000080)
        ctypes.windll.winmm.timeBeginPeriod(1)
    except Exception:  # noqa: BLE001
        pass
    # 必须先声明 DPI 感知：否则 Windows 会把屏幕尺寸报成缩放后的逻辑尺寸（2048×1152），
    # 我们传的游戏坐标（2560×1351 基准）会被算超界、钳到屏幕边缘，点击就落到别处。
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:  # noqa: BLE001
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:  # noqa: BLE001
            pass

    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=float, default=3600.0)
    args = parser.parse_args()

    from jx3auto.core.ps2 import Ps2Keyboard
    from jx3auto.core.window import ensure_foreground, find_game_window

    keyboard = Ps2Keyboard()
    if not keyboard.open():
        log("PS/2 打不开（需要管理员）")
        return 1
    log("服务启动")

    mouse = None
    info = find_game_window()
    u32 = ctypes.windll.user32

    CMD.parent.mkdir(parents=True, exist_ok=True)
    CMD.write_text("", encoding="utf-8")
    offset = 0
    deadline = time.time() + args.seconds
    while time.time() < deadline:
        try:
            text = CMD.read_text(encoding="utf-8-sig")
        except OSError:
            time.sleep(0.05)
            continue
        if len(text) > offset:
            chunk = text[offset:]
            offset = len(text)
            for line in chunk.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    command = json.loads(line)
                except json.JSONDecodeError:
                    continue
                key = str(command.get("key", "space"))
                action = str(command.get("action", "press"))

                if action == "ping":
                    # ping 顺便把游戏拉回前台：客户端读画面时就不会抓到别的窗口
                    ensure_foreground(info.hwnd, timeout_s=0.8)
                    log(f"ping 前台={ctypes.windll.user32.GetForegroundWindow() == info.hwnd}")
                    continue

                if action == "click":
                    # 鼠标左键点击也必须从提权进程发（剑三是高完整性进程，UIPI 会拦普通进程的输入）
                    cx = int(command.get("x", 0))
                    cy = int(command.get("y", 0))
                    try:
                        ensure_foreground(info.hwnd, timeout_s=0.8)
                        button = str(command.get("button", "left")).lower()
                        if button == "right":
                            from jx3auto.core.input import right_click as _click
                        else:
                            from jx3auto.core.input import click as _click

                        _click(
                            cx,
                            cy,
                            hold_ms=int(command.get("hold_ms", 60)),
                            settle_ms=int(command.get("settle_ms", 120)),
                            restore_cursor=bool(command.get("restore", True)),
                        )
                        log(f"{button} click ({cx},{cy}) 前台={ctypes.windll.user32.GetForegroundWindow() == info.hwnd}")
                    except Exception as error:  # noqa: BLE001
                        log(f"click 失败: {error}")
                    continue

                if action == "play":
                    # 原子回放一条按键时间线：客户端只发一条命令，服务端按毫秒执行。
                    # 否则每个键都要 ensure_foreground + 文件轮询，双击 W 的 90ms 间隔
                    # 会被拖成几百毫秒，疾跑就触发不了。
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.5)
                        time.sleep(0.15)
                        released = _play_timeline(
                            keyboard, command.get("events") or [], allow_inject=True
                        )
                        log(f"play done {len(command.get('events') or [])} 事件（补松 {released} 键）")
                    except Exception as error:  # noqa: BLE001 - 单条命令出错不能拖垮服务
                        log(f"play 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "play_range":
                    # 只回放时间线里 [from, to) 这一段，让客户端能在段与段之间纠偏。
                    # 段内仍然原子执行（双击 W 的 90ms 间隔不能被文件轮询拉长）。
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        time.sleep(0.05)
                        events = command.get("events") or []
                        seg_from = float(command.get("from", 0.0))
                        seg_to = float(command.get("to", 1e9))
                        _play_timeline(keyboard, events, seg_from=seg_from, seg_to=seg_to)
                        log(f"play_range done [{seg_from:.1f},{seg_to:.1f}) {len(events)} 事件")
                    except Exception as error:  # noqa: BLE001
                        log(f"play_range 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "jump":
                    # 跳跃 / 二段跳：原子执行。两下空格的间隔（gap_ms）是成败关键，
                    # 分成多条指令发会引入几十毫秒抖动，二段跳就打不出来了。
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        double = bool(command.get("double", False))
                        gap_ms = int(command.get("gap_ms", 220))
                        hold_ms = int(command.get("hold_ms", 520))
                        keyboard.key_down("w")
                        time.sleep(0.12)
                        keyboard.press("space", hold_ms=60)
                        if double:
                            time.sleep(max(0.05, gap_ms / 1000.0))
                            keyboard.press("space", hold_ms=60)
                        time.sleep(max(0.0, hold_ms / 1000.0))
                        keyboard.key_up("w")
                        log(f"jump done double={double} gap={gap_ms}ms hold={hold_ms}ms")
                    except Exception as error:  # noqa: BLE001
                        log(f"jump 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "land_vertical":
                    # 空中收尾：先松 W 退出轻功，再按一下空格——这样是垂直往下落，
                    # 而不是「松 W 转滑行、一路飘出去」（2026-11-29 就是这样冲进悬崖的）。
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        keyboard.key_up("w")
                        time.sleep(0.10)
                        keyboard.press("space", hold_ms=60)
                        log("land_vertical done")
                    except Exception as error:  # noqa: BLE001
                        log(f"land_vertical 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "release_all":
                    # 中止回放用：把所有可能按住的键都松开
                    try:
                        for key in ("w", "a", "s", "d", "space", "shift"):
                            keyboard.key_up(key)
                        log("release_all done")
                    except Exception as error:  # noqa: BLE001
                        log(f"release_all 失败: {error!r}")
                    continue

                if action == "dash":
                    # 只做「双击 W + 按住 W」，不打纵跃。
                    # 大轻功的爬升必须按段位一步步来（见 tools/flight_fly.py）：
                    # 一口气把三段空格塞完，实测只爬到 +4 米，撞山就是这么来的。
                    # 这里只负责把疾跑触发、W 按住，之后由客户端按段位补空格。
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        time.sleep(0.1)
                        keyboard.press("w", hold_ms=40)
                        time.sleep(0.09)
                        keyboard.press("w", hold_ms=40)
                        time.sleep(0.09)
                        keyboard.key_down("w")
                        log("dash done (疾跑 + 按住 W)")
                    except Exception as error:  # noqa: BLE001
                        log(f"dash 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "takeoff":
                    # 大轻功完整起手，照抄已验证脚本 tools/anjian_daxinggong.q 的节奏：
                    # 双击W → 纵跃 → 二三段 → Shift进二级 → 二段 → 平飞(T3)。
                    # 必须原子执行，否则每个命令的 ensure_foreground+轮询会把间隔拉长、双击废掉。
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        time.sleep(0.1)
                        keyboard.press("w", hold_ms=40)
                        time.sleep(0.09)
                        keyboard.press("w", hold_ms=40)
                        time.sleep(0.09)
                        keyboard.key_down("w")   # 之后一直按住，直到 descend/客户端 key_up
                        time.sleep(0.15)
                        keyboard.press("space", hold_ms=40)   # 纵跃 S2
                        time.sleep(0.24)
                        keyboard.press("space", hold_ms=40)   # S3
                        time.sleep(0.26)
                        keyboard.press("space", hold_ms=40)   # S4
                        time.sleep(0.22)
                        # tier=2 才继续进二级到平飞（长距离）；tier=1 停在四段，自然滑翔降落
                        if int(command.get("tier", 1)) >= 2:
                            keyboard.press("shift", hold_ms=40)   # 进二级 T1
                            time.sleep(0.35)
                            keyboard.press("space", hold_ms=40)   # T2
                            time.sleep(0.35)
                            keyboard.press("space", hold_ms=40)   # T3 平飞
                            log("takeoff done (平飞)")
                        else:
                            log("takeoff done (一级四段)")
                    except Exception as error:  # noqa: BLE001
                        log(f"takeoff 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "descend":
                    # 大轻功降落：T4 大提升 → Shift 进 T5 大幅降落 → 松 W
                    try:
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        keyboard.press("space", hold_ms=40)   # T4
                        time.sleep(0.5)
                        keyboard.press("shift", hold_ms=40)   # T5 大幅降落
                        time.sleep(0.4)
                        keyboard.key_up("w")
                        log("descend done")
                    except Exception as error:  # noqa: BLE001
                        log(f"descend 失败: {error!r}")
                        _try_release(keyboard)
                    continue

                if action == "turn":
                    # 转向必须走 Interception 驱动（SendInput/PS2 都驱动不了剑三相机）。
                    # 右键拖动会带动角色朝向；左键只转视角，不改朝向。
                    pixels = int(command.get("pixels", 0))
                    try:
                        if mouse is None:
                            from jx3auto.core.interception_mouse import InterceptionMouse

                            mouse = InterceptionMouse()
                            mouse.open()
                        ensure_foreground(info.hwnd, timeout_s=1.0)
                        mouse.right_drag(pixels, steps=max(6, min(30, abs(pixels) // 12 + 6)))
                        log(f"turn {pixels}px 前台={ctypes.windll.user32.GetForegroundWindow() == info.hwnd}")
                    except Exception as error:  # noqa: BLE001 - 驱动缺失时不要拖垮服务
                        log(f"turn 失败: {error}")
                    continue

                if action == "record":
                    # 在这个「已经提权」的进程里拉起录制器：中间不再弹 UAC、不抢焦点
                    import subprocess

                    seconds = int(command.get("seconds", 300))
                    countdown = int(command.get("countdown", 6))
                    out = command.get("out") or str(ROOT / "data" / "flights" / time.strftime("run_%H%M%S"))
                    ensure_foreground(info.hwnd, timeout_s=1.5)
                    time.sleep(0.5)
                    subprocess.Popen(
                        [
                            sys.executable,
                            str(ROOT / "tools" / "flight_record_task.py"),
                            "--seconds",
                            str(seconds),
                            "--countdown",
                            str(countdown),
                            "--fast",
                            "--quest",
                            "--wait-window",
                            "5",
                            "--out",
                            out,
                        ],
                        cwd=str(ROOT),
                        creationflags=0x08000000,  # CREATE_NO_WINDOW
                        # 录制器的 stdout/stderr 落到文件：无窗口 spawn 出错时完全看不见，
                        # 2026-11-24 就因此查不出「坐标一条没录」的原因
                        stdout=open(ROOT / "debug" / "record_task.log", "a", encoding="utf-8"),
                        stderr=subprocess.STDOUT,
                    )
                    log(f"record start {seconds}s -> {out}")
                    continue

                if action == "ps2_probe":
                    # 诊断用：连续敲一个无害键，记录状态寄存器读数和最长耗时，
                    # 用来判断「8042 输入缓冲一直忙」是偶发还是会复现。
                    ensure_foreground(info.hwnd, timeout_s=1.0)
                    probe_count = int(command.get("count", 200))
                    probe_gap = float(command.get("gap_ms", 2)) / 1000.0
                    ok_count = 0
                    fail_count = 0
                    worst_ms = 0.0
                    seen_status: dict[int, int] = {}
                    raw = lib_status = None
                    try:
                        raw = keyboard._lib
                    except AttributeError:
                        raw = None
                    for i in range(probe_count):
                        if raw is not None:
                            try:
                                st = int(raw.Inp32(0x64))
                                seen_status[st] = seen_status.get(st, 0) + 1
                            except Exception:  # noqa: BLE001
                                pass
                        t0 = time.perf_counter()
                        try:
                            keyboard.press("shift", hold_ms=10)
                            ok_count += 1
                        except Exception as error:  # noqa: BLE001
                            fail_count += 1
                            st = -1
                            if raw is not None:
                                try:
                                    st = int(raw.Inp32(0x64))
                                except Exception:  # noqa: BLE001
                                    pass
                            log(f"ps2_probe fail #{i}: {error} status=0x{st:02X}")
                            if fail_count >= 5:
                                break
                        spent = (time.perf_counter() - t0) * 1000.0
                        worst_ms = max(worst_ms, spent)
                        time.sleep(probe_gap)
                    log(
                        f"ps2_probe done ok={ok_count} fails={fail_count} "
                        f"worst={worst_ms:.1f}ms status={dict(sorted(seen_status.items()))}"
                    )
                    continue

                # 每次按键前都把游戏拉回前台：用项目里的 ensure_foreground，
                # 它用 AttachThreadInput，比裸 SetForegroundWindow 可靠
                ok_fg = ensure_foreground(info.hwnd, timeout_s=1.0)
                time.sleep(0.05)
                try:
                    if action == "down":
                        keyboard.key_down(key)
                    elif action == "up":
                        keyboard.key_up(key)
                    else:
                        keyboard.press(key, hold_ms=int(command.get("hold_ms", 50)))
                    log(f"{action} {key} 激活={ok_fg} 前台={ctypes.windll.user32.GetForegroundWindow() == info.hwnd}")
                except Exception as error:  # noqa: BLE001
                    log(f"{action} {key} 失败: {error}")
        time.sleep(0.03)

    keyboard.close()
    log("服务结束")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
