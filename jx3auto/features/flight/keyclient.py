"""按键客户端：往常驻按键服务的指令文件里追加命令。

为什么不让脚本自己提权按键：每起一次提权进程，UAC 会把游戏窗口挤掉、焦点跑丢，
接着发出去的键（比如双击 W）就被系统吃掉。改成「提权服务常驻 + 客户端写文件」，
客户端是普通权限，不会抢焦点。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CMD = ROOT / "debug" / "key_cmd.jsonl"


class KeyClient:
    def __init__(self, path: Path | str = DEFAULT_CMD) -> None:
        self.path = Path(path)

    def _send(self, payload: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="ascii", newline="\n") as handle:
            handle.write(json.dumps(payload) + "\n")

    def press(self, key: str = "space", hold_ms: int = 50) -> None:
        self._send({"key": key, "hold_ms": hold_ms, "action": "press"})

    def key_down(self, key: str = "w") -> None:
        self._send({"key": key, "action": "down"})

    def key_up(self, key: str = "w") -> None:
        self._send({"key": key, "action": "up"})

    def play(self, events: list[dict]) -> None:
        """原子回放一条按键时间线（[{dt, key, down}]）。

        时间线交给提权服务按毫秒执行；客户端一下一个键发的话，双击 W 会被拉长失效。
        """
        self._send({"action": "play", "events": list(events)})

    def play_range(self, events: list[dict], start: float, end: float) -> None:
        """只回放时间线的 [start, end) 段，段间可由客户端纠偏。"""
        self._send({"action": "play_range", "events": list(events),
                    "from": float(start), "to": float(end)})

    def inject(self, key: str, hold_ms: int = 30) -> None:
        """回放运行中注入一次按键（服务端在按键间隙执行，不打断时间线）。"""
        path = self.path.parent / "key_inject.jsonl"
        with path.open("a", encoding="ascii", newline="\n") as handle:
            handle.write(json.dumps({"key": key, "hold_ms": int(hold_ms)}) + "\n")

    def clear_cancel(self) -> None:
        """清掉残留的取消标志。

        2026-12-02 踩坑：中止时写了 key_cancel，若服务端没来得及消费，
        下一次 play 会「一开始就被取消」——日志里 play cancelled 紧跟 play done，
        一个键都没发，表现成「起飞失败、位移 0」。
        """
        try:
            (self.path.parent / "key_cancel").unlink(missing_ok=True)
        except OSError:
            pass

    def clear_inject(self) -> None:
        try:
            (self.path.parent / "key_inject.jsonl").write_text("", encoding="utf-8")
        except OSError:
            pass

    def clear_heartbeat(self) -> None:
        """清掉上一轮回放的「按键服务还活着」心跳文件。"""
        try:
            (self.path.parent / "key_play_heartbeat").unlink(missing_ok=True)
        except OSError:
            pass

    def clear_play_clock(self) -> None:
        """清掉上一轮的回放起点时刻文件，免得等到旧值。"""
        try:
            (self.path.parent / "key_play_clock").unlink(missing_ok=True)
        except OSError:
            pass

    def play_started_epoch(self, timeout: float = 1.5) -> float | None:
        """等服务端写出本轮回放的起点 epoch 秒（time.time() 口径）。

        2026-12-25：客户端用发命令后的 time.time() 当起始时刻，服务端要
        ensure_foreground + sleep(0.15) 才开始放 → elapsed 永远偏早 0.3~1 秒，
        「距下次纵跃」的时机判断与回放真正结束时刻全错位。超时返回 None。
        """
        clock = self.path.parent / "key_play_clock"
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                return float(clock.read_text(encoding="ascii").strip())
            except (OSError, ValueError):
                time.sleep(0.02)
        return None

    def play_heartbeat_age(self) -> float | None:
        """回放心跳文件的年龄（秒）。文件不存在返回 None。"""
        try:
            return time.time() - (self.path.parent / "key_play_heartbeat").stat().st_mtime
        except OSError:
            return None

    def cancel_play(self) -> None:
        """中止正在执行的 play：写标志文件，服务端每条按键前会检查它。"""
        flag = self.path.parent / "key_cancel"
        try:
            flag.write_text("cancel", encoding="utf-8")
        except OSError:
            pass

    def release_all(self) -> None:
        """把 w/a/s/d/space/shift 全部松开——回放中止时的兜底。"""
        self._send({"action": "release_all"})

    def dash(self) -> None:
        """只做「双击 W + 按住 W」，不替客户端打纵跃。

        二级大轻功的爬升要按段位一步步按空格（见 cruise.Tier2Pilot），
        一次性把空格塞完只爬到 +4 米——2026-11-24 撞山就是这个原因。
        """
        self._send({"action": "dash"})

    def takeoff(self, hold_w_ms: int = 150, tier: int = 1) -> None:
        """大轻功起手。整个序列在按键服务里原子执行，时序不会被打散。

        原因（2026-11-22）：客户端发一串 press，每个命令都要先 ensure_foreground +
        文件轮询，双击 W 的 90ms 间隔被拉长到几百毫秒，疾跑就触发不了。
        """
        self._send({"action": "takeoff", "tier": int(tier)})

    def tap_twice(self, key: str = "w", gap_ms: int = 90) -> None:
        """双击（不按住）。"""
        self.press(key, hold_ms=40)
        time.sleep(gap_ms / 1000.0)
        self.press(key, hold_ms=40)

    def turn(self, pixels: int) -> None:
        """鼠标转向：右键拖动会带动角色朝向（左键只转视角，不改朝向）。

        pixels 为负向左、正向右。实测约 15 像素/度。
        """
        if pixels:
            self._send({"action": "turn", "pixels": int(pixels)})

    def turn_key(self, key: str, hold_ms: int) -> None:
        """键盘转向：按住左右转快捷键指定毫秒（比鼠标拖动稳，且不会歪镜头）。"""
        self.press(key, hold_ms=int(hold_ms))

    def ping(self, timeout: float = 1.5) -> bool:
        """发一个 ping，看服务有没有在 1.5 秒内响应。

        比读日志可靠：服务被强杀时不会写「服务结束」，日志会骗人。
        """
        log = self.path.parent / "key_server.log"
        try:
            before = log.stat().st_mtime if log.exists() else 0.0
            before_size = log.stat().st_size if log.exists() else 0
        except OSError:
            before, before_size = 0.0, 0
        self._send({"action": "ping"})
        deadline = time.time() + timeout
        while time.time() < deadline:
            time.sleep(0.1)
            try:
                if log.exists() and log.stat().st_size > before_size:
                    tail = log.read_text(encoding="utf-8", errors="ignore").splitlines()[-3:]
                    if any("ping" in line for line in tail):
                        return True
            except OSError:
                pass
        return False

    def require_server(self) -> None:
        if not self.ping():
            raise RuntimeError("按键服务无响应（debug/key_server.log），先重启它：会话里跑 debug/restart_server*.ps1")

    def click(self, x: int, y: int) -> None:
        """让提权服务在屏幕坐标处左键点击（普通进程的点击会被 UIPI 拦掉）。"""
        self._send({"action": "click", "x": int(x), "y": int(y)})

    def right_click(self, x: int, y: int) -> None:
        """右键点击（使用物品/打开菜单）。"""
        self._send({"action": "click", "x": int(x), "y": int(y), "button": "right"})

    def jump(self, double: bool = False, gap_ms: int = 220, hold_ms: int = 520) -> None:
        """按住 W + 空格跳；double=True 时空中补一下空格（二段跳，能过更高的石头）。

        gap_ms 是两下空格的间隔——二段跳成败全看它，交给服务端原子执行，
        不要从客户端分两次发（几十毫秒抖动就会打不出来）。
        """
        self._send({"action": "jump", "double": bool(double),
                    "gap_ms": int(gap_ms), "hold_ms": int(hold_ms)})

    def land_vertical(self) -> None:
        """空中收尾：松 W 退出轻功，再按一下空格垂直下落。

        只松 W 会从「大轻功」转成「滑行」，角色仍往前飘（2026-11-29 直接飘下悬崖）。
        """
        self._send({"action": "land_vertical"})

    def descend(self) -> None:
        """大轻功降落：T4 大提升 → Shift T5 大幅降落 → 松 W（原子执行）。"""
        self._send({"action": "descend"})
