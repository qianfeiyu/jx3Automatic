"""启动/停止/查看提权按键服务（通过计划任务 JX3-KeyServer，不需要 UAC）。

前提：管理员已跑过一次 tools/setup_keyserver_task.ps1 注册任务。

用法：
  python tools/keyserver_ctl.py status
  python tools/keyserver_ctl.py start
  python tools/keyserver_ctl.py stop
  python tools/keyserver_ctl.py restart
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASK = "JX3-KeyServer"
LOG = ROOT / "debug" / "key_server.log"
SETUP = ROOT / "tools" / "setup_keyserver_task.ps1"


def schtasks(*args: str, timeout: float = 20.0) -> tuple[int, str]:
    try:
        done = subprocess.run(
            ["schtasks", *args],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="ignore",
            timeout=timeout,
        )
        return done.returncode, (done.stdout or "") + (done.stderr or "")
    except FileNotFoundError:
        return 1, "找不到 schtasks"


def task_exists() -> bool:
    code, out = schtasks("/query", "/tn", TASK)
    return code == 0 and "ERROR" not in out.upper()


def task_state() -> str:
    code, out = schtasks("/query", "/tn", TASK, "/fo", "LIST", "/v")
    if code != 0:
        return "missing"
    for line in out.splitlines():
        text = line.strip()
        if text.startswith("Status") or text.startswith("状态"):
            return text.split(":", 1)[-1].strip() or "unknown"
    return "unknown"


def log_size() -> int:
    try:
        return LOG.stat().st_size
    except OSError:
        return 0


def tail_log(count: int = 6) -> list[str]:
    try:
        return LOG.read_text(encoding="utf-8", errors="ignore").splitlines()[-count:]
    except OSError:
        return []


def start(wait_s: float = 8.0) -> int:
    if not task_exists():
        print(f"计划任务 {TASK} 不存在。先让管理员跑一次：")
        print(f"  powershell -NoProfile -ExecutionPolicy Bypass -File {SETUP}")
        return 2
    before = log_size()
    code, out = schtasks("/run", "/tn", TASK)
    if code != 0:
        print("启动失败：", out.strip())
        return 3
    deadline = time.time() + wait_s
    while time.time() < deadline:
        time.sleep(0.4)
        lines = tail_log(4)
        if log_size() > before and any("服务启动" in line or "打不开" in line for line in lines):
            if any("打不开" in line for line in lines):
                print("服务起来了但 PS/2 打不开（任务没提权）")
                return 4
            print("按键服务已启动")
            return 0
    print("等了", wait_s, "秒没看到「服务启动」，看 debug/key_server.log 和 key_server_stdout.log")
    return 5


def stop() -> int:
    if not task_exists():
        print(f"计划任务 {TASK} 不存在")
        return 2
    code, out = schtasks("/end", "/tn", TASK)
    print("已停止" if code == 0 else f"停止失败：{out.strip()}")
    return 0 if code == 0 else 3


def status() -> int:
    if not task_exists():
        print(f"计划任务 {TASK}: 未注册（管理员跑一次 {SETUP.name} -StartNow）")
    else:
        print(f"计划任务 {TASK}: {task_state()}")
    print(f"日志 {LOG.name}: {log_size()} 字节 / {len(tail_log(999))} 行")
    for line in tail_log(5):
        print("  ", line)
    from jx3auto.features.flight.keyclient import KeyClient

    print("ping:", "通" if KeyClient().ping() else "不通")
    return 0


def main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "status"
    if command == "status":
        return status()
    if command == "start":
        return start()
    if command == "stop":
        return stop()
    if command == "restart":
        stop()
        time.sleep(1.0)
        return start()
    print(__doc__)
    return 1


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
