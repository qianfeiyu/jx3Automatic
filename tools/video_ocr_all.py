"""全文 OCR 每帧顶部区域，收集阶段字和距离。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2
from rapidocr_onnxruntime import RapidOCR

VIDEO = r"F:/360MoveData/Users/59655/Documents/Bandicam/接任务到交互柒柒.mp4"
STEP = 4

def main():
    cap = cv2.VideoCapture(VIDEO)
    fps = cap.get(cv2.CAP_PROP_FPS)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    engine = RapidOCR()
    idx = 0
    while idx < n:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break
        t = idx / fps
        strip = frame[60:360, 500:2100]
        res, _ = engine(strip)
        texts = [str(x[1]) for x in (res or [])]
        keys = [x for x in texts if any(k in x for k in ("逍遥", "鹤意", "段", "尺"))]
        if keys:
            print(f"{t:5.2f}s  {' | '.join(keys)[:80]}")
        idx += STEP

raise SystemExit(main())
