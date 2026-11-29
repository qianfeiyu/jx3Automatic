"""按键采集：轮询物理按键状态，输出状态变化事件。"""

from __future__ import annotations

import ctypes
import threading
import time
from typing import Callable

_VK = {
    "space": 0x20,
    "shift": 0x10,
    "w": 0x57,
    "a": 0x41,
    "s": 0x53,
    "d": 0x44,
    "lbutton": 0x01,
    "rbutton": 0x02,
}


def _win_down(key: str) -> bool:
    vk = _VK[key]
    return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8001)


class KeySource:
    """每 poll 一次，返回自上次以来发生的 down/up 事件。"""

    def __init__(
        self,
        down_fn: Callable[[str], bool] | None = None,
        keys: list[str] | None = None,
    ) -> None:
        self._down = down_fn or _win_down
        self.keys = keys or ["space", "shift", "w"]
        self._state: dict[str, bool] = {k: False for k in self.keys}

    def poll(self, t: float | None = None) -> list[dict]:
        now = time.time() if t is None else t
        events: list[dict] = []
        for key in self.keys:
            is_down = bool(self._down(key))
            if is_down == self._state.get(key, False):
                continue
            self._state[key] = is_down
            events.append({"t": round(now, 3), "key": key, "down": is_down})
        return events


class FastKeySource:
    """后台线程以 200Hz 轮询按键，主循环随时来取。

    为什么要单独开线程：主循环只有 10Hz，而一次按键只按住 40ms，
    10Hz 轮询有 60% 概率完全漏掉（实测 90 秒只记到 35 次空格，间隔却长达 2 秒）。
    200Hz 下 40ms 的按键一定会被采到。
    """

    def __init__(
        self,
        down_fn: Callable[[str], bool] | None = None,
        keys: list[str] | None = None,
        interval: float = 0.005,
    ) -> None:
        self._down = down_fn or _win_down
        self.keys = keys or ["space", "shift", "w"]
        self.interval = interval
        self._state: dict[str, bool] = {k: False for k in self.keys}
        self._events: list[dict] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.is_set():
            now = time.time()
            with self._lock:
                for key in self.keys:
                    is_down = bool(self._down(key))
                    if is_down == self._state.get(key, False):
                        continue
                    self._state[key] = is_down
                    self._events.append({"t": round(now, 3), "key": key, "down": is_down})
            time.sleep(self.interval)

    def poll(self, t: float | None = None) -> list[dict]:
        with self._lock:
            events, self._events = self._events, []
        return events

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
