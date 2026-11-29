"""key_server 的无控制台启动器（给计划任务用，pythonw.exe 跑，不弹黑框）。

为什么要多这一层：pythonw 没有控制台，import 期报错会静默消失。
这里把 stdout/stderr 重定向到 debug/key_server_stdout.log，再用 key_server 自己的
debug/key_server.log（"服务启动"）判断是否真的起来了。
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "debug" / "key_server_stdout.log"
LOG.parent.mkdir(parents=True, exist_ok=True)


def main() -> int:
    stream = LOG.open("a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream
    try:
        sys.path.insert(0, str(ROOT))
        sys.path.insert(0, str(ROOT / "tools"))
        import key_server

        return key_server.main()
    except SystemExit as exit_signal:
        return int(exit_signal.code or 0)
    except BaseException:  # noqa: BLE001 - 无控制台环境下必须自己记录
        traceback.print_exc()
        return 1
    finally:
        stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
