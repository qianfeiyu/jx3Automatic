"""右侧交互列表选人：按 F 之前先确认【F】落在目标 NPC 上。

2026-12-23 实测（主人截图）：站在柒柒旁边时，右侧交互列表第一条是
「山木【F】」，柒柒排在第二条。直接按 F 打开的是山木的剧情对话
（整屏过场、UI 隐藏），后面的「画灵符」自然找不到。

主人的办法：按 ESC 退出，朝目标方向走一小步，等「柒柒」跑到列表第一条
（带【F】）再按 F。朝目标走用地图坐标/朝向对齐（make_nudge），与相机朝向
无关——不能写死按 D: 相机转个方向，D 就变成往左了。
"""

from __future__ import annotations

import json
import math
import re
import time
from pathlib import Path

from jx3auto.core.ocr import ocr_texts

# 右侧交互列表区域（2560×1351 客户端坐标）。含「化解」等按钮的区域会误读，
# 所以左边界从 1680 起（2026-12-23 实测：1680~1980 只读到三条目）。
INTERACT_REGION = (1680, 620, 300, 270)

# 「山木【F】」里的【F】/「山木[F]」
_F_MARK = re.compile(r"[【\[]\s*[Ff]\s*[】\]]")

# OCR 会把周围面板的标题也框进来读成条目（2026-12-28 实测读到
# 「目标/焦点列表」「毛目标/焦点列表」）。这些不是交互项，直接排除。
_NOISE_WORDS = ("目标", "焦点", "列表", "统计", "伤害", "面板")

# ESC 弹出系统菜单时的特征文字（误触了要再 ESC 关掉）
SYSTEM_MENU_TEXTS = ("系统设置", "退出游戏", "返回角色")

_ROOT = Path(__file__).resolve().parents[3]


def clean_name(text: str) -> str:
    """「山木【F】」→「山木」。"""
    return _F_MARK.sub("", str(text)).strip()


def _squash(name: str) -> str:
    """把连续重复的字压成一个：「柒柒」→「柒」。"""
    return re.sub(r"(.)\1+", r"\1", str(name))


def names_match(expected: str, got: str | None) -> bool:
    """OCR 会吞字：目标「柒柒」读成「柒」也要认。

    2026-12-28 实测：交互列表第一条一直读成「柒」（少读一个字），
    精确比对永远不等 → 在柒柒旁边挪了 12 次小步都没按 F。
    规则：完全相等、包含关系（吞字/多字）、或重复字压平后相等。
    """
    if not got:
        return False
    if got == expected:
        return True
    if expected and (got in expected or expected in got):
        return True
    return _squash(got) == _squash(expected)


def _in_region(center: tuple[int, int]) -> bool:
    x, y = center
    rx, ry, rw, rh = INTERACT_REGION
    return rx <= x <= rx + rw and ry <= y <= ry + rh


def parse_entries(rows: list) -> list[tuple[str, tuple[int, int]]]:
    """把 OCR 行过滤成交互列表条目，按屏幕 y 从上到下排序。"""
    out: list[tuple[str, tuple[int, int]]] = []
    for text, center in rows:
        if not _in_region(center):
            continue
        name = clean_name(text)
        if not name or len(name) > 8 or any(ch.isdigit() for ch in name):
            continue
        if any(word in name for word in _NOISE_WORDS):
            continue
        out.append((name, center))
    out.sort(key=lambda item: item[1][1])
    return out


def f_target(frame) -> str | None:
    """当前按 F 会交互到谁：列表里带【F】标记的那条；没标就取第一条。"""
    rows = ocr_texts(frame, INTERACT_REGION)
    for text, center in rows:
        if _F_MARK.search(str(text)):
            name = clean_name(text)
            if name:
                return name
    entries = parse_entries(rows)
    return entries[0][0] if entries else None


def _compass_offset() -> float:
    try:
        data = json.loads((_ROOT / "models" / "compass.json").read_text(encoding="utf-8"))
        return float(data["arrow_offset"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def make_nudge(frame_fn, keys, goal_x: float, goal_y: float, *,
               arrow_offset: float | None = None, step_s: float = 0.25):
    """返回「朝目标坐标挪一小步」的函数：按地图方位对齐再按 W，与相机朝向无关。"""
    from jx3auto.features.flight.align import align_bearing
    from jx3auto.features.flight.arrow_heading import MinimapHeading
    from jx3auto.features.flight.coords import read_coords

    if arrow_offset is None:
        arrow_offset = _compass_offset()
    reader = MinimapHeading()

    def heading():
        got = reader.angle(frame_fn(), max_jump=180.0)
        if got is None:
            return None
        return (got + arrow_offset) % 360.0

    def nudge():
        here = read_coords(frame_fn())
        if here is None:
            print("    挪步：读不到坐标")
            return
        dx, dy = goal_x - here.x, goal_y - here.y
        brg = (90.0 - math.degrees(math.atan2(dy, dx))) % 360.0
        align_bearing(brg, heading, keys, tol=10.0, rounds=3, fine=False)
        keys.key_down("w")
        time.sleep(step_s)
        keys.key_up("w")
        time.sleep(0.35)

    return nudge


def ensure_interact_target(
    frame_fn,
    keys,
    name: str,
    *,
    toward=None,
    tries: int = 12,
    settle_s: float = 0.4,
    log=print,
) -> bool:
    """让按 F 交互到的对象变成 name。

    - 列表第一条就是它 → True
    - 列表在、第一条不是它 → 调 toward()（朝目标 NPC 挪一小步，地图方位对齐）再读
    - 列表看不见（对话/过场把 UI 藏了）→ ESC 退出；若是 ESC 弹出的系统菜单，
      再按一次关掉
    """
    from jx3auto.core.ocr import has_text

    for attempt in range(1, tries + 1):
        frame = frame_fn()
        target = f_target(frame)
        if names_match(name, target):
            return True
        rows = parse_entries(ocr_texts(frame, INTERACT_REGION))
        if rows or target:
            log(f"    交互列表第一条是「{target}」，不是「{name}」（第 {attempt} 次）→ 朝「{name}」挪一小步")
            if toward is None:
                log("    没有「朝目标挪步」的方法，不盲走")
                return False
            toward()
            time.sleep(settle_s)
            continue
        log(f"    看不到交互列表（可能过场对话把界面藏了）（第 {attempt} 次）→ ESC 退出")
        keys.press("esc", hold_ms=80)
        time.sleep(0.5)
        frame = frame_fn()
        if any(has_text(frame, word) for word in SYSTEM_MENU_TEXTS):
            log("    ESC 弹出了系统菜单 → 再 ESC 关掉")
            keys.press("esc", hold_ms=80)
            time.sleep(0.4)
    log(f"    试了 {tries} 次，「{name}」还是不在交互列表第一条")
    return False
