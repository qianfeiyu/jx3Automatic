"""路引图标检测诊断：打印各候选的匹配分数与下方距离文字，用来定阈值。

    python tools/marker_debug.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from jx3auto.features.flight.quest import MarkerDistanceReader, parse_distance  # noqa: E402

TEMPLATE_DIR = ROOT / "templates" / "flight" / "quest"


def match_candidates(frame, limit: int = 6) -> list[tuple[float, tuple[int, int, int, int]]]:
    """自己做一遍模板匹配，顺便把分数带出来（reader.find_all 只返回框）。"""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    found: list[tuple[float, int, int, int, int]] = []
    for path in sorted(TEMPLATE_DIR.glob("marker*.png")):
        template = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
        if template is None:
            continue
        template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        th, tw = template.shape[:2]
        for scale in (0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.1):
            tw_s = max(8, int(tw * scale * 0.5))
            th_s = max(8, int(th * scale * 0.5))
            if tw_s >= small.shape[1] or th_s >= small.shape[0]:
                continue
            resized = cv2.resize(template, (tw_s, th_s), interpolation=cv2.INTER_AREA)
            result = cv2.matchTemplate(small, resized, cv2.TM_CCOEFF_NORMED)
            for _ in range(limit):
                _min, max_val, _min_loc, max_loc = cv2.minMaxLoc(result)
                if max_val < 0.2:
                    break
                found.append(
                    (max_val, max_loc[0] * 2, max_loc[1] * 2, int(tw * scale), int(th * scale))
                )
                x0 = max(0, max_loc[0] - tw_s // 2)
                y0 = max(0, max_loc[1] - th_s // 2)
                result[y0 : y0 + th_s, x0 : x0 + tw_s] = -1.0
    found.sort(key=lambda item: -item[0])
    return [(score, (x, y, w, h)) for score, x, y, w, h in found[:limit]]


def main() -> int:
    import os

    os.environ.setdefault("JX3_CAPTURE_METHOD", "screen")
    from jx3auto.core.capture import grab_window
    from jx3auto.core.window import ensure_foreground, find_window

    info = find_window(title_contains=["剑网3", "剑侠情缘", "JX3Client"])
    ensure_foreground(info.hwnd)
    frame = grab_window(info)

    reader = MarkerDistanceReader(TEMPLATE_DIR / "marker.png", threshold=0.2)
    if reader._ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        reader._ocr = RapidOCR()

    candidates = match_candidates(frame)
    print(f"候选 {len(candidates)} 个（分数 / 框 / 下方文字 / 解析出的距离）：")
    good: list[float] = []
    for score, (x, y, w, h) in candidates:
        left = max(0, x + reader.dx)
        top = max(0, y + h + reader.dy)
        crop = frame[top : top + reader.height, left : left + reader.width]
        text = ""
        number = None
        if crop.size:
            if reader.scale != 1.0:
                crop = cv2.resize(
                    crop, None, fx=reader.scale, fy=reader.scale, interpolation=cv2.INTER_CUBIC
                )
            result, _ = reader._ocr(crop, use_det=False, use_cls=False, use_rec=True)
            if result:
                text = " ".join(str(row[0] if len(row) == 2 else row[1]) for row in result)
                number = parse_distance(text)
        if number is not None:
            good.append(score)
        print(f"  {score:.3f}  ({x},{y},{w},{h})  文字={text!r}  距离={number}")

    if good:
        print(f"\n能读到距离的候选共 {len(good)} 个，最低分 {min(good):.3f}")
        print(f"建议阈值：{max(0.45, min(good) - 0.05):.2f}")
    else:
        print("\n没有任何候选能读到距离——路引可能不在屏幕上（或没接任务）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
