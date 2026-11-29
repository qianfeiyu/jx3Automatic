"""SetCursorPos 把光标移到焦点列表上，再用 Interception 滚轮。"""
import ctypes, time
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.config import load_config
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.run import project_root
from jx3auto.core.session import GameSession, find_game_window

def main():
    root = project_root()
    cfg = load_config(root / "config.yaml")
    info = find_game_window(cfg.get("window", {}))
    session = GameSession(info, cfg.get("input", {}))
    session.focus()
    time.sleep(0.3)
    # 焦点列表中心（客户区坐标 → 屏幕坐标）
    cx, cy = 2050, 900
    left, top = info.client_origin if hasattr(info, "client_origin") else (0, 29)
    ctypes.windll.user32.SetCursorPos(int(cx), int(cy + top))
    time.sleep(0.5)
    out = Path("debug") / "focus"; out.mkdir(parents=True, exist_ok=True)
    save_image(out / "before_scroll.png", grab_window(info))
    with InterceptionMouse() as m:
        m.wheel(rolling=-120, times=6)
    time.sleep(0.8)
    save_image(out / "after_scroll.png", grab_window(info))
    print("done")

raise SystemExit(main())
