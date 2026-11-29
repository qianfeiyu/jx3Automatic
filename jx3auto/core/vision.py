"""Template matching, non-maximum suppression and annotated overlays."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from .capture import load_image


@dataclass(frozen=True)
class Match:
    x: int
    y: int
    width: int
    height: int
    score: float

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.width // 2, self.y + self.height // 2

    @property
    def area(self) -> int:
        return self.width * self.height

    def as_dict(self) -> dict:
        return {
            "x": self.x,
            "y": self.y,
            "w": self.width,
            "h": self.height,
            "cx": self.center[0],
            "cy": self.center[1],
            "score": round(self.score, 4),
        }


def match_template(
    image: np.ndarray,
    template: np.ndarray,
    threshold: float = 0.85,
    max_results: int = 20,
) -> list[Match]:
    """All matches above threshold, best first, with IoU suppression."""
    if image is None or template is None:
        return []
    ih, iw = image.shape[:2]
    th, tw = template.shape[:2]
    if th > ih or tw > iw:
        return []
    result = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    ys, xs = np.where(result >= float(threshold))
    raw: list[Match] = []
    for y, x in zip(ys.tolist(), xs.tolist()):
        raw.append(Match(int(x), int(y), int(tw), int(th), float(result[y, x])))
    raw.sort(key=lambda item: item.score, reverse=True)

    kept: list[Match] = []
    for candidate in raw:
        if any(_iou(candidate, existing) > 0.3 for existing in kept):
            continue
        kept.append(candidate)
        if len(kept) >= max_results:
            break
    return kept


def best_match(
    image: np.ndarray,
    template: np.ndarray,
    threshold: float = 0.85,
) -> Match | None:
    matches = match_template(image, template, threshold=threshold, max_results=1)
    return matches[0] if matches else None


def best_match_in_region(
    image: np.ndarray,
    template: np.ndarray,
    box: tuple[int, int, int, int],
    threshold: float = 0.85,
) -> Match | None:
    """Best match inside ``box`` = (x, y, w, h); the result stays in image coords."""
    if image is None or template is None:
        return None
    x, y, w, h = (int(value) for value in box)
    x1 = min(image.shape[1], x + w)
    y1 = min(image.shape[0], y + h)
    x0, y0 = max(0, x), max(0, y)
    if x1 - x0 < template.shape[1] or y1 - y0 < template.shape[0]:
        return None
    match = best_match(image[y0:y1, x0:x1], template, threshold=threshold)
    if match is None:
        return None
    return Match(match.x + x0, match.y + y0, match.width, match.height, match.score)


def count_dots(
    image: np.ndarray,
    box: tuple[int, int, int, int],
    min_area: int = 8,
    brightness: int = 150,
) -> int:
    """数框内亮色小圆点（密码框里那串点），用于校验输入长度。"""
    if image is None:
        return 0
    x, y, w, h = (int(value) for value in box)
    x1 = min(image.shape[1], x + w)
    y1 = min(image.shape[0], y + h)
    x0, y0 = max(0, x), max(0, y)
    if x1 <= x0 or y1 <= y0:
        return 0
    gray = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    _, mask = cv2.threshold(gray, int(brightness), 255, cv2.THRESH_BINARY)
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    found = 0
    for index in range(1, count):
        _, _, width, height, area = stats[index]
        if area < int(min_area):
            continue
        if width <= 0 or height <= 0:
            continue
        ratio = max(width, height) / min(width, height)
        if ratio <= 2.0:
            found += 1
    return found


def _iou(a: Match, b: Match) -> float:
    left = max(a.x, b.x)
    top = max(a.y, b.y)
    right = min(a.x + a.width, b.x + b.width)
    bottom = min(a.y + a.height, b.y + b.height)
    if right <= left or bottom <= top:
        return 0.0
    intersection = (right - left) * (bottom - top)
    union = a.area + b.area - intersection
    return intersection / union if union else 0.0


def annotate(image: np.ndarray, matches: list[Match], label: str = "match") -> np.ndarray:
    out = image.copy()
    for index, match in enumerate(matches):
        color = (0, 220, 0) if index == 0 else (0, 160, 255)
        cv2.rectangle(out, (match.x, match.y), (match.x + match.width, match.y + match.height), color, 2)
        cx, cy = match.center
        cv2.drawMarker(out, (cx, cy), color, cv2.MARKER_CROSS, 18, 2)
        text = f"{label} {match.score:.3f}"
        cv2.putText(
            out,
            text,
            (match.x, max(16, match.y - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            color,
            1,
            cv2.LINE_AA,
        )
    return out


def load_template(path: str | Path) -> np.ndarray:
    template = load_image(path)
    if template.ndim != 3 or template.shape[2] != 3:
        raise ValueError(f"template must be a 3-channel image: {path}")
    return template
