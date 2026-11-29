"""二级（鹤意）平飞维持与降落。

规则全部来自 2026-11-17 实飞教训（tools/flight_fly.py），不是猜的：

① 二级 T3 就是「平飞」——**松手滑翔，别按空格**。按空格会触发「大提升」，
   越飞越高、飞过头（v1 每隔 0.95 秒按一次就是这么废的）。
② 掉出 T3 才补按一次空格（间隔 ≥0.6 秒）。
③ 降落看段位走：T4 按 Shift 进 T5（大幅降落），T5 保持 W 自动落地。
④ **绝对不能松 W**：松 W = 退出大轻功，人会直接掉下去（一级可以直接松手落地，
   二级不行——2026-11-22 摔死那次就是懵着松了手）。

段位来源：界面「逍遥游·N段」= stage 1，「鹤意·N段」= stage 2，stage 0 = 不在轻功里。
"""

from __future__ import annotations

JUMP_GAP = 0.40      # 一级一、二段的起跳节奏
CLIMB_GAP = 0.50     # 一级三四段的爬升节奏
RECOVER_GAP = 0.60   # 从平飞掉出去时的补按间隔
SHIFT_GAP = 1.30     # 两次 Shift 之间至少隔这么久
LANDED_GAP = 1.20    # 段位消失这么久才算落地


class Tier2Pilot:
    """按段位决定「该不该按键」。只管执行，不管导航（距离判断在调用方）。"""

    def __init__(self, keys, log=print, confirm_frames: int = 2) -> None:
        self.keys = keys
        self.log = log
        # 用 -inf 初始化：刚起飞那一下必须允许立刻按，否则会被节流挡掉
        self.last_press = float("-inf")
        self.last_shift = float("-inf")
        self.presses = 0
        self.shifts = 0
        # 段位读数去抖：同一组 (stage, seg) 连续出现 confirm_frames 帧才采信
        self.confirm_frames = max(1, int(confirm_frames))
        self._pair: tuple[int, int] | None = None
        self._pair_count = 0
        self._confirmed: tuple[int, int] | None = None

    # --- 去抖 ---
    def observe(self, stage: int, seg: int) -> tuple[int, int]:
        """喂一帧段位读数，返回**当前可信**的 (stage, seg)。

        段号 OCR 抖得厉害（实测 1-0 / 1-2 / 1-4 / 0-0 来回跳），
        直接用会让补按节奏乱掉，所以要求连续几帧一致才采信；
        期间沿用上一次可信值。
        """
        pair = (int(stage), int(seg))
        if pair == self._pair:
            self._pair_count += 1
        else:
            self._pair, self._pair_count = pair, 1
        if self._pair_count >= self.confirm_frames:
            self._confirmed = pair
        return self._confirmed or pair

    def update(self, stage: int, seg: int, now: float, *, descending: bool = False) -> str:
        """fly_to 的入口：先按去抖后的段位，再分派到 cruise / descend。"""
        stage, seg = self.observe(stage, seg)
        if descending:
            return self.descend(stage, seg, now)
        return self.cruise(stage, seg, now)

    # --- 按键（自带节流）---
    def _space(self, now: float, why: str) -> bool:
        if now - self.last_press < RECOVER_GAP:
            return False
        self.keys.press("space", hold_ms=40)
        self.last_press = now
        self.presses += 1
        self.log(f"   {why}（空格#{self.presses}）")
        return True

    def _shift(self, now: float, why: str) -> bool:
        if now - self.last_shift < SHIFT_GAP:
            return False
        self.keys.press("shift", hold_ms=40)
        self.last_shift = now
        self.shifts += 1
        self.log(f"   {why}（Shift#{self.shifts}）")
        return True

    # --- 平飞维持 ---
    def cruise(self, stage: int, seg: int, now: float) -> str:
        """平飞/爬升阶段。返回 plane / recover / climb / wait。

        **这个函数永远不会返回「落地」**：段位位图里除了逍遥游(1)和鹤意(2)，
        还有第三类文字「疾跑纵跃」(3)——起飞起手那几个字就是它。
        2026-11-24 首飞就是因为把 stage 3 当成「不在轻功里」直接松了 W，
        人还没爬起来就掉下去撞山。落地只由调用方按「段位持续为零」判断。
        """
        if seg == 0:
            # 段号没读出来（模板只认到「逍遥游」没认到「N段」）。这时候瞎按空格
            # 会把节奏打乱——2026-11-24 首飞就因此连按 34 次空格、爬升始终没起来。
            return "wait"
        if stage == 2:
            if seg == 3:
                return "plane"          # 平飞：什么都不按，滑翔
            self._space(now, f"二级{seg}段 → 补按回平飞")
            return "recover"
        if stage == 1:
            if seg >= 5:
                self._shift(now, f"一级{seg}段 → Shift 进二级")
                return "climb"
            self._space(now, f"一级{seg}段 → 继续爬升")
            return "climb"
        # stage 3（疾跑纵跃）或其他阶段：起手过渡，保持 W 等它进逍遥游
        return "wait"

    # --- 降落 ---
    def descend(self, stage: int, seg: int, now: float) -> str:
        """降落阶段。返回 working / landed。"""
        if stage == 0:
            return "landed"
        if stage == 2:
            if seg == 5:
                return "working"        # T5 大幅降落：保持 W 让它自己落
            if seg == 4:
                self._shift(now, "T4 → Shift 切鹤意五段")
                return "working"
            self._space(now, f"二级{seg}段 → 推向 T4")
            return "working"
        if stage == 1:
            if seg >= 3:
                self._shift(now, f"一级{seg}段 → Shift 进二级")
            else:
                self._space(now, f"一级{seg}段 → 起跳")
            return "working"
        return "landed"
