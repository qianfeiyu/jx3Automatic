"""分析大轻功视频：抽帧 OCR 顶部金色阶段字，输出时间轴。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import cv2
from rapidocr_onnxruntime import RapidOCR

VIDEO = r"F:/360MoveData/Users/59655/Documents/Bandicam/接任务到交互柒柒.mp4"
STEP = 6  # 每 6 帧约 0.2s

def main():
    cap = cv2.VideoCapture(VIDEO)
    fps = cap.get(cv2.CAP_PROP_FPS)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    engine = RapidOCR()
    hits = []
    idx = 0
    while idx < n:
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break
        t = idx / fps
        strip = frame[120:300, 700:1900]
        res, _ = engine(strip)
        text = " ".join(str(x[1]) for x in (res or []))
        for key in ("逍遥游", "鹤意", "疾跑", "纵跃"):
            if key in text:
                hits.append((round(t, 2), text.strip()[:40]))
                print(f"{t:5.2f}s  {text.strip()[:60]}")
                break
        idx += STEP
    print("hits:", len(hits))

raise SystemExit(main())
