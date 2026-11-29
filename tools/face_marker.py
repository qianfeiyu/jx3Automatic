"""对准路引标记：右键微调直到标记水平居中。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2
from jx3auto.core.capture import grab_window, save_image
from jx3auto.core.interception_mouse import InterceptionMouse
from jx3auto.core.window import ensure_foreground, find_window
from jx3auto.features.nav.marker import face_marker

def main():
    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    tpl = cv2.imread("templates/nav/marker_luyin.png")
    mouse = InterceptionMouse(); mouse.open()
    try:
        ok = face_marker(info, mouse, tpl, log=print)
        save_image(Path("debug") / "nav" / "face_marker.png", grab_window(info))
    finally:
        mouse.close()
    print("face ok", ok)
    return 0

raise SystemExit(main())
