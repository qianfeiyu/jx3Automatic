"""测试：抓图找标签 → 右键拖 → 再抓图看标签偏移是否变化。"""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.ps2 import Ps2Keyboard
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav import task

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    if info is None:
        print("no window"); return 2
    ensure_foreground(info.hwnd); time.sleep(0.3)
    tpl, mask, prompt = task.load_templates()
    kb = Ps2Keyboard(); kb.open()
    mouse = InterceptionMouse(); mouse.open()
    try:
        f1 = grab_window(info)
        m1 = task._masked_match(f1, tpl, mask, 0.8)
        print("before", None if m1 is None else (round(m1[0]), round(m1[1]), round(m1[2], 3)))
        if m1 is not None:
            dx = int(m1[0] - f1.shape[1] / 2)
            print("drag dx", dx)
            mouse.right_drag(dx=dx, steps=15)
            time.sleep(0.5)
            f2 = grab_window(info)
            m2 = task._masked_match(f2, tpl, mask, 0.8)
            print("after", None if m2 is None else (round(m2[0]), round(m2[1]), round(m2[2], 3)))
    finally:
        mouse.close(); kb.close()
    return 0

raise SystemExit(main())
