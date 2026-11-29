"""视觉伺服转向：把路引图标压在屏幕中央，就等于一直朝着目标飞。

为什么用图标位置而不是坐标算角度：
  坐标能算出「目标在世界里的方位」，但游戏不告诉我们「当前镜头朝哪」，
  没有朝向就换不出「该往哪转」。而图标在屏幕上的左右位置，正好就是这个问题的答案：
  图标偏左 → 目标在左 → 向左转；居中 → 正对目标。

实测（2026-11-18）：约 900 像素 ≈ 90 度，右键拖动会带动角色朝向。
"""

from __future__ import annotations

# 屏幕中线附近这点偏差不用转（手抖、图标自身宽度都会造成小偏差）
DEADZONE = 0.05
# 误差 → 像素：误差 1.0（图标在屏幕边缘）大约需要转 45 度
GAIN = 700.0
# 单次转向上限（约 40 度）。太小会「转不动/转不够」，实测 2026-11-17 就是转不够。
MAX_PIXELS = 600
# 实测标定（2026-11-17 主人肉眼校验）：225 像素 ≈ 15 度 → 15 像素/度
PIXELS_PER_DEGREE = 15.0
# 键盘转向标定（2026-11-17）：按住 [ 两次各 200ms 合计约 75 度 → 187.5 度/秒
# 复测（2026-11-19 小地图箭头读数）：按 240ms 实际转约 39 度 → ~163 度/秒。
# 再复测（2026-11-22，16 次重复）：同一条 120ms 命令转 10~38 度（中位 24）→ 约 200 度/秒，但波动 ±50%。
# 结论：这个常数只够「粗调」，别用来定瞄准。精确转向走 closed-loop：jx3auto.features.flight.align
# 偏小一点更安全：闭环会补足，转过头反而要转回来。
DEGREES_PER_SECOND = 200.0
# 实测（2026-11-19 用坐标位移验证，最可靠的一次）：
#   按 ] → 罗盘朝向 +51（顺时针，向右）
#   按 [ → 相反（逆时针，向左）
# 所以键位就是主人设的那样：左 [ 右 ]。之前几次判断反了，是因为拿 HUD 读数当依据。
TURN_LEFT_KEY = "["
TURN_RIGHT_KEY = "]"


def deg_to_pixels(degrees: float) -> int:
    """角度 → 鼠标拖动像素。"""
    return int(round(degrees * PIXELS_PER_DEGREE))


def deg_to_ms(degrees: float, *, minimum: int = 60) -> int:
    """角度 → 按住转向键的毫秒数（键盘转向，比鼠标拖动稳）。"""
    ms = abs(degrees) / DEGREES_PER_SECOND * 1000.0
    return int(max(minimum, round(ms)))


def turn_key_for(degrees: float) -> str:
    """负角度按左转键，正角度按右转键。"""
    return TURN_LEFT_KEY if degrees < 0 else TURN_RIGHT_KEY


def offset(box: tuple[int, int, int, int] | None, frame_width: int) -> float | None:
    """图标中心相对屏幕中心的偏移，-1 最左、+1 最右。"""
    if not box or frame_width <= 0:
        return None
    x, _y, w, _h = box
    center = x + w / 2.0
    return (center - frame_width / 2.0) / (frame_width / 2.0)


def turn_pixels(error: float | None, *, gain: float = GAIN, limit: int = MAX_PIXELS) -> int:
    """把偏移换算成鼠标拖动像素；死区内返回 0。"""
    if error is None or abs(error) < DEADZONE:
        return 0
    raw = error * gain
    return int(max(-limit, min(limit, raw)))


def turn_degrees(error: float | None, *, degrees_per_unit: float = 60.0, limit: float = 45.0) -> float:
    """把屏幕偏移换算成需要转的角度。

    error=±1 表示图标贴到屏幕边缘，大约对应 60 度；单次最多转 45 度，
    避免一次转飞（转多了还要转回来，反而更慢）。
    """
    if error is None or abs(error) < DEADZONE:
        return 0.0
    raw = error * degrees_per_unit
    return max(-limit, min(limit, raw))
