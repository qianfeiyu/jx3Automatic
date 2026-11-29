"""阶段字识别：屏幕顶部金色「逍遥游·N段 / 鹤意·N段」。

设计 §6.2：主用真键做标签，阶段字只做校验与遮挡兜底。因此这里优先走
模板匹配（毫秒级，能扛一整集几百帧），模板缺失时才退回 OCR（慢，用来
冷启动切模板）。

模板命名：``s<阶段类>_<名字>.png``，例如 ``s1_yaoyaoyou.png``。只裁文字
本身，不要带背景。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, NamedTuple

import cv2
import numpy as np

# 与 dataset 的 stage onehot(4) 对齐
STAGE_NONE = 0
STAGE_YIJI = 1      # 逍遥游（一级）
STAGE_ERJI = 2      # 鹤意（二级）
STAGE_OTHER = 3     # 疾跑段 / 纵跃段 / 认不出来的轻功字

STAGE_NAMES = {
    STAGE_NONE: "无",
    STAGE_YIJI: "逍遥游",
    STAGE_ERJI: "鹤意",
    STAGE_OTHER: "其他",
}

# 段位：中文数字与阿拉伯数字都认
_SEG_RE = re.compile(r"([一二三四五六七八九十]|\d+)\s*(?:段|阶)")
_CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_TEMPLATE_RE = re.compile(r"^s(\d+)_")


class StageInfo(NamedTuple):
    stage: int
    seg: int          # 0 = 未知
    raw: str
    src: str          # "template" | "ocr" | "none"
    score: float = 0.0


def parse_stage_text(text: str) -> StageInfo | None:
    """从 OCR 文本里认出阶段与段位；认不出返回 None。

    金色书法字体会被认错几个字（鹤→鹅、遥→逸/选/进、逍→道），所以不用
    整词精确匹配，只看「意 + 鹤/鹅」判二级、「游」判一级——认错字也稳。

    段位映射（2026-11-12 与主人确认）：
      一级 6 段 =「疾跑段」「纵跃段」「一段」「二段」「三段」「四段」
        → 前两个不编号，所以「N段」实际是 S(N+2)
      二级 5 段 =「鹤意一段」…「鹤意五段」→ 直接就是 T1~T5
    """
    raw = (text or "").strip()
    if not raw:
        return None
    seg = 0
    match = _SEG_RE.search(raw)
    if match:
        token = match.group(1)
        seg = _CN_NUM.get(token) or (int(token) if token.isdigit() else 0)
    # 二级时界面同时显示「逍遥游·鹤意」，所以先判鹤意
    if "鹤" in raw or "鹅" in raw:
        return StageInfo(STAGE_ERJI, min(seg, 5), raw, "ocr")
    if "游" in raw or "遥" in raw or "逍" in raw or "道" in raw:
        # 一级：疾跑=1、纵跃=2，之后「N段」对应 S(N+2)
        # 书法字会把「逍遥游」认成「道遥/道连/通/遥」等，所以四个字沾一个就算
        if "疾跑" in raw:
            return StageInfo(STAGE_YIJI, 1, raw, "ocr")
        if "纵跃" in raw or "跃段" in raw:
            return StageInfo(STAGE_YIJI, 2, raw, "ocr")
        if seg:
            return StageInfo(STAGE_YIJI, min(seg + 2, 6), raw, "ocr")
        return StageInfo(STAGE_YIJI, 0, raw, "ocr")
    if "疾跑" in raw or "纵跃" in raw or "轻功" in raw:
        return StageInfo(STAGE_OTHER, seg, raw, "ocr")
    # 别的门派轻功名（不同门派阶段字不一样），带「N段」就算一个阶段
    if match:
        return StageInfo(STAGE_OTHER, seg, raw, "ocr")
    return None


def crop_band(frame: np.ndarray, region: tuple[int, int] | None) -> np.ndarray:
    """取 y∈[y0,y1) 的整宽条带；region 为空则整帧。"""
    if frame is None or frame.size == 0:
        return frame
    if not region:
        return frame
    h = frame.shape[0]
    y0 = max(0, min(int(region[0]), h))
    y1 = max(y0 + 1, min(int(region[1]), h))
    return frame[y0:y1, :]


def crop_box(frame: np.ndarray, box: tuple[int, int, int, int] | None) -> np.ndarray:
    """取 (x0, y0, x1, y1) 的矩形；越界自动夹紧。"""
    if frame is None or frame.size == 0 or not box:
        return frame
    h, w = frame.shape[:2]
    x0 = max(0, min(int(box[0]), w))
    y0 = max(0, min(int(box[1]), h))
    x1 = max(x0 + 1, min(int(box[2]), w))
    y1 = max(y0 + 1, min(int(box[3]), h))
    return frame[y0:y1, x0:x1]


def gold_mask(image: np.ndarray) -> np.ndarray:
    """金色字体的二值掩膜：去掉背景（天空/雪地）后只留笔画，匹配才稳。"""
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, (15, 60, 150), (35, 255, 255))


def _to_gray(image: np.ndarray) -> np.ndarray:
    if image.ndim == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image


class StageReader:
    """读一帧的阶段字。模板优先，OCR 兜底。"""

    def __init__(
        self,
        template_dir: Path | None = None,
        region: tuple[int, int] | None = (0, 200),
        *,
        threshold: float = 0.72,
        allow_ocr: bool = True,
        ocr_scale: float = 0.5,
    ) -> None:
        self.template_dir = Path(template_dir) if template_dir else None
        self.region = region
        self.threshold = threshold
        self.allow_ocr = allow_ocr
        self.ocr_scale = ocr_scale
        self._templates: list[tuple[int, np.ndarray]] | None = None
        self._ocr = None

    # --- 模板 ---------------------------------------------------------
    def _crop(self, frame: np.ndarray) -> np.ndarray:
        """region 是 2 元组（整宽条带）或 4 元组（矩形框）。"""
        if self.region and len(self.region) == 4:
            return crop_box(frame, self.region)  # type: ignore[arg-type]
        return crop_band(frame, self.region)  # type: ignore[arg-type]

    @property
    def templates(self) -> list[tuple[int, np.ndarray]]:
        if self._templates is None:
            self._templates = self._load_templates()
        return self._templates

    def _load_templates(self) -> list[tuple[int, np.ndarray]]:
        out: list[tuple[int, np.ndarray]] = []
        if not self.template_dir or not self.template_dir.is_dir():
            return out
        for path in sorted(self.template_dir.glob("*.png")):
            match = _TEMPLATE_RE.match(path.name)
            if not match:
                continue
            image = cv2.imdecode(np.fromfile(str(path), dtype=np.uint8), cv2.IMREAD_COLOR)
            if image is None or image.size == 0:
                continue
            out.append((int(match.group(1)), gold_mask(image)))
        return out

    def match_template(self, frame: np.ndarray) -> StageInfo | None:
        best_by_stage: dict[int, tuple[float, str]] = {}
        templates = self.templates
        if not templates or frame is None or frame.size == 0:
            return None
        band = gold_mask(self._crop(frame))
        for stage, tpl in templates:
            if tpl.shape[0] > band.shape[0] or tpl.shape[1] > band.shape[1]:
                continue
            result = cv2.matchTemplate(band, tpl, cv2.TM_CCOEFF_NORMED)
            score = float(result.max())
            if stage not in best_by_stage or score > best_by_stage[stage][0]:
                best_by_stage[stage] = (score, f"s{stage}")
        if not best_by_stage:
            return None
        # 二级时界面同时显示「逍遥游·鹤意」，所以按阶段序号大的优先
        for stage in sorted(best_by_stage, reverse=True):
            score, name = best_by_stage[stage]
            if score >= self.threshold:
                return StageInfo(stage, 0, name, "template", round(score, 3))
        self.last_scores = {k: round(v[0], 3) for k, v in best_by_stage.items()}
        return None

    # --- OCR ----------------------------------------------------------
    def ocr_text(self, frame: np.ndarray) -> str:
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR

            self._ocr = RapidOCR()
        crop = self._crop(frame)
        if self.ocr_scale and self.ocr_scale != 1.0:
            crop = cv2.resize(
                crop, None, fx=self.ocr_scale, fy=self.ocr_scale, interpolation=cv2.INTER_CUBIC
            )
        # 矩形框里只有一行字：跳过检测直接识别，14ms 而不是 1 秒
        if self.region and len(self.region) == 4:
            result, _ = self._ocr(crop, use_det=False, use_cls=False, use_rec=True)
        else:
            result, _ = self._ocr(crop)
        if not result:
            return ""
        texts: list[str] = []
        for row in result:
            if not row:
                continue
            texts.append(str(row[0] if len(row) == 2 else row[1]))
        return " ".join(texts)

    def read(self, frame: np.ndarray) -> StageInfo:
        """返回阶段；认不出就是 STAGE_NONE。"""
        hit = self.match_template(frame)
        if hit is not None:
            return hit
        if self.allow_ocr:
            text = self.ocr_text(frame)
            parsed = parse_stage_text(text)
            if parsed is not None:
                return parsed
            if text.strip():
                return StageInfo(STAGE_NONE, 0, text.strip()[:40], "ocr")
        return StageInfo(STAGE_NONE, 0, "", "none")

    def probe(self, frame: np.ndarray) -> str:
        """只拿文本（切模板时用）。"""
        return self.ocr_text(frame)


def read_stage_texts(frames: Iterable[np.ndarray], reader: StageReader) -> list[StageInfo]:
    return [reader.read(frame) for frame in frames]
