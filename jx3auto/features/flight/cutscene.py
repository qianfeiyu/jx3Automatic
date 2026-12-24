"""过场对话（UI 隐藏 + 底部字幕）的识别与跳过。

2026-12-24 实测：抄碑文读条结束后弹出「玄唐和尚」过场对话——没有任务面板、
也没有【F】提示，整屏 UI 隐藏只留底部字幕。紧接着飞行回放做起点校验，
read_coords_robust 连试 3 轮 × 6 采样全读不到坐标，拖了 204.8 秒才 exit 4。
按一次 F 过场就推进/结束（5.8 秒后坐标恢复可读）。

这里先用一个便宜的特征判断 UI 是否被隐藏（底部技能栏的彩色像素占比：
正常界面 0.7+，过场 0.0x），UI 隐藏时才 OCR 底部字幕区确认是不是过场，
确认后才按 F 推进——平白按 F 可能误开 NPC 对话。
"""
from __future__ import annotations

# 底部字幕区（2560x1351 客户区）：说话人名 + 台词
SUBTITLE_REGION = (800, 1120, 1600, 200)
# 底部技能栏的归一化框（正常界面塞满彩色技能图标，过场时整块是场景）
SKILLBAR_BOX = (0.36, 0.80, 0.64, 0.93)
UI_SAT_THRESHOLD = 0.05
MIN_CJK = 6


def _ui_hidden(frame) -> bool:
    """底部技能栏几乎没有饱和色块 → UI 被隐藏（过场/全屏面板）。"""
    import cv2

    if frame is None or getattr(frame, "size", 0) == 0:
        return False
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = SKILLBAR_BOX
    crop = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
    if crop.size == 0:
        return False
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    return float((hsv[..., 1] > 90).mean()) < UI_SAT_THRESHOLD


def subtitle_text(frame) -> str:
    """底部字幕区里够长的一行中文（说话人/台词）；没有就返回空串。"""
    if frame is None or getattr(frame, "size", 0) == 0:
        return ""
    from jx3auto.core.ocr import ocr_texts

    for text, _center in ocr_texts(frame, SUBTITLE_REGION):
        cjk = sum(1 for ch in str(text) if "\u4e00" <= ch <= "\u9fff")
        if cjk >= MIN_CJK:
            return str(text)
    return ""


def in_cutscene(frame) -> bool:
    """UI 隐藏 + 底部有字幕 → 过场对话里。"""
    return _ui_hidden(frame) and bool(subtitle_text(frame))


def skip_cutscene(grab, keys, max_presses: int = 8, wait_s: float = 0.7) -> int:
    """如果在过场对话里，按 F 推进直到字幕消失。返回按了几次 F。"""
    import time

    pressed = 0
    for _ in range(max_presses):
        if not in_cutscene(grab()):
            break
        keys.press("f", hold_ms=60)
        pressed += 1
        time.sleep(wait_s)
    return pressed
