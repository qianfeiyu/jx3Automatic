"""把鼠标移到焦点列表上滚轮下翻，找「活动任务」条目。"""
import time
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.config import load_config
from jx3auto.core.run import project_root
from jx3auto.core.input import wheel
from jx3auto.core.session import GameSession, find_game_window

def main():
    root = project_root()
    cfg = load_config(root / "config.yaml")
    info = find_game_window(cfg.get("window", {}))
    session = GameSession(info, cfg.get("input", {}))
    session.focus()
    time.sleep(0.3)
    session.click_client(1950, 1000)
    time.sleep(0.3)
    wheel(delta=-120, times=8)
    time.sleep(0.8)
    out = Path("debug") / "focus"
    out.mkdir(parents=True, exist_ok=True)
    save_image(out / "scrolled.png", grab_window(info))
    print("scrolled")

raise SystemExit(main())
