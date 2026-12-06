"""屏幕坐标：从游戏界面上读「当前位置」那串坐标（茗伊：系统 → 信息显示 → 打开当前位置）。

为什么不读内存、不注入 DLL：把坐标显示在界面上是游戏官方/插件自己的功能，
我们只是截屏 + 认字，和 README 里的承诺一致。

速度：只跑识别（use_det=False）时实测 15–20ms/次，5–10Hz 完全够；整帧跑
检测要 1 秒以上，所以**必须先按固定区域裁好**，别让它在整屏上找字。
"""

from __future__ import annotations

import math

import re
import time
from typing import Callable

import cv2
import numpy as np

from jx3auto.features.flight.coords import Coord, parse_coord_line, parse_coord_tolerant

_MAP_ID_RE = re.compile(r"\[[^\]]*\]")
# 检测框有时会把「[」裁掉，只剩「713]…」；地图编号位数不固定（7、713 都见过）
_LEADING_ID_RE = re.compile(r"^\s*\d{1,4}\]")
# 坐标行的形状：三组数字用逗号/点隔开（X 4~6 位、Y 4~6 位、Z 6~8 位）
_COORD_SHAPE_RE = re.compile(r"\d{4,6}\s*[,.]\s*\d{4,6}\s*[,.]\s*\d{5,8}")


# 单帧内出现这么大的位移，基本可以断定是「锁错框」，不是真的移动
JUMP_SUSPECT_UNITS = 30000.0


def clean_coord_text(text: str) -> str:
    """剥掉地图编号前缀：`[713]` 或（丢了左括号的）`713]`。"""
    return _LEADING_ID_RE.sub("", _MAP_ID_RE.sub("", text or "")).strip()


def crop_region(frame: np.ndarray, region: tuple[int, int, int, int] | None) -> np.ndarray:
    """region 是 (x, y, w, h)；None 表示整帧。越界自动夹紧。"""
    if frame is None or frame.size == 0 or not region:
        return frame
    x, y, w, h = (int(v) for v in region)
    fh, fw = frame.shape[:2]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(fw, x + max(1, w)), min(fh, y + max(1, h))
    if x1 <= x0 or y1 <= y0:
        return frame
    return frame[y0:y1, x0:x1]


class ScreenCoordReader:
    """按固定区域识别坐标文本。OCR 可注入，便于离线测试。"""

    def __init__(
        self,
        region: tuple[int, int, int, int] | None = None,
        *,
        regions: list[tuple[int, int, int, int]] | None = None,
        scale: float = 2.0,
        ocr_fn: Callable[[np.ndarray], str] | None = None,
    ) -> None:
        self.region = tuple(region) if region else None
        # 候选带不再需要那么宽：精确框由检测模式锁定。regions 仅作无检测时的回退。
        self.regions = [tuple(r) for r in (regions or []) if r]
        self.scale = float(scale)
        self.relock_after = 4  # 连续失败多少次就重新检测定位
        self._ocr_fn = ocr_fn
        self._engine = None
        self._last = None  # 上一帧的坐标，给容错解析当参照
        self._fail_streak = 0
        self._last_digits = 0  # 上次成功读到的数字位数：用来识别「被截断」的残值
        self._next_detect_allowed = 0.0  # 检测失败后的冷却截止时间
        # 检测模式的候选搜索框：**先窄后宽**。
        # 大框会把坐标行下方的面板（「谁在看我?」、头像卡）一起框进来，识别直接返回空
        # ——2026-11-24 实测：宽框 (2100,230,460,140) 读空，而贴行的窄框能读全。
        self.search_boxes = [
            (2320, 258, 200, 34),   # 贴行窄框，正常首选用它
            (2280, 240, 300, 60),   # 略放，应对字体/缩放变化
            (2100, 230, 460, 140),  # 兜底宽框（UI 缩放变了才用得上）
        ]
        self.search_box = self.search_boxes[0]   # 兼容旧引用

    # --- OCR ----------------------------------------------------------
    def _default_ocr(self, image: np.ndarray) -> str:
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        result, _ = self._engine(image, use_det=False, use_cls=False, use_rec=True)
        if not result:
            return ""
        # rapidocr 整图检测返回 [box, text, score]，只跑识别时返回 [text, score]
        texts: list[str] = []
        for row in result:
            if not row:
                continue
            texts.append(str(row[0] if len(row) == 2 else row[1]))
        return " ".join(texts)

    def read_text_detected(self, frame: np.ndarray, *, region=None) -> str:
        """整框走「检测+识别」：适合底色变化、字被图标/方括号包围的情况。

        默认的 _default_ocr 用的是 use_det=False（只识别），前提是框已经紧贴数字。
        走到亮色雪地时坐标条底色一变，只识别会读出「A 10721」这类乱码，
        而带检测的整框识别反而正确（2026-12-05 实机对比）。
        """
        crop = crop_region(frame, region if region is not None else self.region)
        if crop is None or crop.size == 0:
            return ""
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        result, _ = self._engine(crop)
        texts = [str(row[1]) for row in (result or []) if row and len(row) >= 2]
        return " ".join(texts).strip()

    def read(self, frame: np.ndarray) -> Coord | None:
        """识别坐标（带一个「固定区域 + 带检测 OCR」的兜底）。"""
        coord = self._read_inner(frame)
        if coord is not None:
            return coord
        return self._fixed_fallback(frame)

    def _fixed_fallback(self, frame: np.ndarray) -> Coord | None:
        """最后一道兜底：在几个固定候选框上做「带检测」的整框识别。

        走到亮色地形时坐标条底色会变，锁定框+只识别的组合会读成乱码，
        而带检测的整框识别能读对。这里只在正常路径全失败时尝试，代价可以接受。
        """
        boxes = [
            self.region,
            (2260, 230, 320, 80),
            (2260, 240, 300, 60),
            (2200, 220, 360, 120),
        ]
        for box in boxes:
            if not box:
                continue
            text = clean_coord_text(self.read_text_detected(frame, region=box))
            if not text:
                continue
            coord = self._line_first(text)
            if coord is not None:
                self._last = coord
                self._fail_streak = 0
                return coord
        return None

    def _read_inner(self, frame: np.ndarray) -> Coord | None:
        """识别坐标（原主路径）。

        先「检测定位」锁定那行的精确框，之后用「只识别」读这个框（快）。
        连续失败（位置漂了）就重新检测。检测约 1.9 秒，只在启动/漂移时发生一次。
        """
        # 还没锁定，或者连续失败到阈值 → 用检测模式重新定位
        if self.region is None or self._fail_streak >= self.relock_after:
            # 检测失败（region 仍为空）后冷却 1.5 秒，别每一帧都重跑 3 秒的检测
            if self.region is None and time.time() < self._next_detect_allowed:
                return None
            coord = self._detect_and_lock(frame)
            if coord is not None:
                self._last = coord
                self._fail_streak = 0
                return coord
            self._fail_streak += 1
            self._next_detect_allowed = time.time() + 0.4
            return None

        # 已锁定：只识别这个精确框。
        # 识别模型会偶发吞末尾数字（同一位置一会儿 7 位一会儿 6 位），
        # 所以同一帧用两个倍率各读一次，取位数多的那个。
        best: Coord | None = None
        best_digits = -1
        for factor in (self.scale, self.scale * 1.6):
            text = clean_coord_text(self.read_text(frame, region=self.region, scale=factor))
            coord = self._tolerant_first_checked(text)
            if coord is None:
                continue
            digits = self._coord_digits(coord)
            if digits > best_digits:
                best, best_digits = coord, digits
        if best is None:
            text = clean_coord_text(self.read_text_binary(frame, region=self.region))
            best = self._tolerant_first_checked(text)
        if best is not None:
            # 一帧内跳几千单位不可能（最快的大轻功也就 ~2500 单位/秒）。
            # 出现这种跳变，八成是锁错框了：丢掉锁定、重新检测一次再说。
            if self._last is not None:
                jump = math.hypot(best.x - self._last.x, best.y - self._last.y)
                if jump > JUMP_SUSPECT_UNITS:
                    self.reset()
                    redetected = self._detect_and_lock(frame)
                    if redetected is not None:
                        self._last = redetected
                        return redetected
                    return None
            self._last = best
            self._fail_streak = 0
            return best
        self._fail_streak += 1
        return None

    def reset(self) -> None:
        """丢掉锁定的框，下次 read 重新全屏检测。

        为什么需要：锁定的是「哪一行」，一旦锁到了屏幕上别的数字（NPC 名字里的数字、
        任务次数之类），之后每次读的都是**稳定但错误**的值——多次采样取众数也挡不住
        （2026-11-29 实测：人明明在若兰旁边，连读 8 次都是 558 尺外的假坐标）。
        """
        self.region = None
        self._last = None
        self._fail_streak = 0
        self._next_detect_allowed = 0.0

    def _detect_and_lock(self, frame: np.ndarray) -> Coord | None:
        """检测模式找坐标行：慢（约 2 秒），但能把整行从别的 UI 里精确分出来。

        找到后把那一行的 bbox 设成 self.region，之后 read() 就用只识别读这个框。
        """
        if self._engine is None:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
        for box in self.search_boxes:
            got = self._detect_in_box(frame, box)
            if got is not None:
                return got
        return None

    def _detect_in_box(self, frame: np.ndarray, box: tuple[int, int, int, int]) -> Coord | None:
        """在一个候选框里做检测+验证。命中就锁定 region 并返回坐标。"""
        x, y, w, h = box
        crop = crop_region(frame, (x, y, w, h))
        if crop is None or crop.size == 0:
            return None
        result, _ = self._engine(crop)
        for row in result or []:
            raw_text = str(row[1] if len(row) > 2 else row[0])
            # 先剥地图编号（检测框常把「[」裁掉，只剩 713]…），再按形状筛
            text = clean_coord_text(raw_text)
            if not _COORD_SHAPE_RE.search(text):
                continue
            coord = self._line_first(text)
            if coord is None:
                continue
            # 锁框前先验证：用「只识别」在这个框上重读一次，结果要一致才算锁定成功
            if len(row) > 2 and isinstance(row[0], (list, tuple)):
                points = row[0]
                xs = [p[0] for p in points]
                ys = [p[1] for p in points]
                # 留白要够：检测框往往卡得比字紧，右边切一点就会少读一位
                # （实测 (2287,275,278,36) 只能读到 "179342,11351"，加宽后才完整）
                # 上下留白要克制：框太高（实测 47px）会把空白也喂给识别模型，
                # 结果每个字段都吞一位（21377,14813,1160256 → 72137,1483 160256）。
                # 收到 32~36px 高、左右略放，就能读全。
                candidate = (
                    max(0, int(min(xs) + x) - 16),
                    max(0, int(min(ys) + y) - 5),
                    int(max(xs) - min(xs)) + 44,
                    int(max(ys) - min(ys)) + 14,
                )
                verify_text = clean_coord_text(
                    self.read_text(frame, region=candidate, scale=max(4.0, self.scale))
                )
                verify = self._line_first_checked(verify_text)
                if verify is None:
                    # 验证读不全（常见是末尾漏一位）：用检测结果直接锁定，
                    # 位置照样可信，后续帧继续纠正数值
                    verify = coord
                self.region = candidate
                return verify
            return coord
        # 检测没结果时的兜底：小框上 RapidOCR 的「检测」经常直接返回空
        # （200x34 这种尺寸它不认为是文本行），但「只识别」是能读的。
        # 这段是 2026-11-25 从录制条带补坐标时发现的：整批条带全被判失败。
        fallback = self._identify_only(frame, box)
        if fallback is not None:
            self.region = box
            return fallback
        return None

    def _identify_only(self, frame: np.ndarray, box: tuple[int, int, int, int]) -> Coord | None:
        """跳过检测，直接在给定框上做识别+校验。

        必须试多个倍率：同一个框在 4.0 倍下会把 z 读成 5 位（24757,12421,15930），
        6.4 倍或二值化才能读全 1159360。
        """
        # 1.0（原尺寸）必须试：坐标条底色一变（比如走到亮色雪地上），
        # 放大反而把字糊在一起，原尺寸能读、放大读不出（2026-12-05 实机）。
        scales = [1.0, self.scale, self.scale * 1.6, max(4.0, self.scale), 2.0]
        for scale in scales:
            text = clean_coord_text(self.read_text(frame, region=box, scale=scale))
            if not text:
                continue
            coord = self._line_first(text)
            # 15 而不是 17：纯阳宫某些位置 y 只有 4 位（x5+y4+z7=16），
            # 老阈值会把它当「被截断的残值」丢掉，导致整片区域读不到坐标
            # （2026-12-05 实机：站在雪堆旁连续读到 None）。
            # 截断保护仍由 _checked 的「位数不能少于上次」兜住。
            if coord is not None and self._coord_digits(coord) >= 15:
                return coord
        text = clean_coord_text(self.read_text_binary(frame, region=box))
        if text:
            return self._line_first(text)
        text = clean_coord_text(self.read_text_detected(frame, region=box))
        if text:
            return self._line_first(text)
        return None


    # --- 解析辅助：把「严格逗号解析 → 容错解析」的三种组合收成方法 ----------
    def _line_first(self, text: str):
        """检测/固定框路径：先严格逗号解析，失败再容错解析（不做截断保护）。"""
        return (
            self._accept(parse_coord_line(text), strict_parse=True, ignore_continuity=True)
            or self._accept(parse_coord_tolerant(text, self._last), ignore_continuity=True)
        )

    def _line_first_checked(self, text: str):
        """锁框验证路径：严格解析 + 截断保护（位数不能比上次少）。"""
        return self._checked(
            text,
            self._accept(parse_coord_line(text), strict_parse=True, ignore_continuity=True),
        )

    def _tolerant_first_checked(self, text: str):
        """锁定框路径：框窄容易丢逗号，容错解析优先，再过截断保护。"""
        return self._checked(
            text,
            self._accept(parse_coord_tolerant(text, self._last) or parse_coord_line(text)),
        )

    @staticmethod
    def _coord_digits(coord: Coord) -> int:
        """这个坐标自身的位数（不含粘连的地图编号、尺/秒等文字）。"""
        return sum(len(str(int(v))) for v in (coord.x, coord.y, coord.z))

    def _checked(self, text: str, coord: Coord | None) -> Coord | None:
        """拦住「被截断」的残值。

        实测飞行中 OCR 常吞末尾数字（15935→1595、1165→116），而这些残值仍能通过
        范围/连续性检查，于是被当成真坐标，导航就会算错方向。
        规则：坐标自身的位数不能比**上一个被接受的坐标**少。

        注意：基准只能跟着「被接受的坐标」走，绝不能只升不降——2026-11-22 一次
        多读一位就把基准永久抬高，之后所有正常读数都被拒，导航彻底瞎掉。
        基准在 _accept 成功时更新。
        """
        if coord is None:
            return None
        if self._coord_digits(coord) < self._last_digits:
            return None
        return coord

    def _accept(
        self, coord: Coord | None, *, strict_parse: bool = False, ignore_continuity: bool = False
    ) -> Coord | None:
        """最后一道关：数值必须在合理范围内，否则宁可不要（错值比缺值更坏）。

        ignore_continuity=True 用于「检测模式」的结果：那一行文字是带逗号整行识别出来的，
        可信度高于历史帧。否则一旦 _last 被一次漏位污染，之后所有帧都会被连续性检查否掉，
        形成「读错一次就永远恢复不了」的死锁。
        """
        if coord is None:
            return None
        # 范围校验一律执行（strict_parse 也不例外）：垃圾文本常被解析成 0,0,0。
        # 下限按实测收紧：漏位残值会短一位（1159360→159360、25122→7251），
        # 所以要求 x/y 至少 5 位、z 至少 7 位——这一条能挡掉绝大部分残值。
        # x/y 收紧到 5 位数：实测本作坐标都是 5 位（24719 / 76124 / 18884…），
        # 而 OCR 偶尔会把地图编号的 1 粘到前面（76124 → 176124，6 位）。
        # 这个范围直接把粘位值挡掉，不必再靠「位数只能变多」那套间接判断。
        # 下限放到 1000：本作坐标不全是 5 位——纯阳宫某处 y 就是 4 位（9327），
        # 老规则会把整片区域判成读不到（2026-12-05 实机排查）。
        # 粘位值（76124→176124 这种 6 位）仍由上界 99999 挡住。
        if not (1_000 <= coord.x <= 99_999 and 1_000 <= coord.y <= 99_999):
            return None
        if not (1_000_000 <= coord.z <= 9_999_999):
            return None
        last = self._last
        if last is not None:
            # 0.2 秒内高度不可能变化超过 25 米；阈值随时间放大（斜降/坠落时相邻
            # 读数可能隔 0.5 秒以上），按时间给额度、最少 25 米。
            last_ts = getattr(last, "ts", None)
            elapsed = max(0.2, float(getattr(coord, "ts", 0.0)) - float(last_ts)) if last_ts else 0.2
            # ignore_continuity 本意是「信任检测结果、允许大跨度」，但跨度也得有物理
            # 上限——否则截断残值（24762→4762，差 20000 单位）和假跳变会从检测/固定框
            # 路径漏进来（2026-12-06 实测：30 尺的真人飞行被录成 316 尺）。
            # 规则：上一帧只要在 5 秒内，就仍做连续性检查；超过 5 秒（重新检测/长时间
            # 没读）才跳过、允许从头接受，这样既挡假值又不会死锁。
            if not ignore_continuity or elapsed <= 5.0:
                elapsed = min(elapsed, 3.0)
                allowed_z = max(25_000.0, 120_000.0 * elapsed)
                if abs(coord.z - last.z) > allowed_z:
                    return None
                # 水平按最大 4000 单位/秒 + 400 余量：正常飞行（实测 1250 单位/秒）
                # 不会误伤，粘位/截断/假跳变一定被挡。
                allowed_xy = 400.0 + 4000.0 * elapsed
                if abs(coord.x - last.x) > allowed_xy or abs(coord.y - last.y) > allowed_xy:
                    return None
        # 截断守卫：位数变少 且 数值离得远 → 一定是 OCR 丢了位（12491→1249、25122→7251）。
        # 纯「位数变少」会误伤「从 5 位 y 区域走到 4 位 y 区域」，所以要求同时离得远。
        if (self._last is not None and self._last_digits
                and self._coord_digits(coord) < self._last_digits
                and (abs(coord.x - last.x) > 5000.0 or abs(coord.y - last.y) > 5000.0)):
            return None
        # 位数基准只跟着「被接受的坐标」走（见 _checked 的说明）
        self._last_digits = self._coord_digits(coord)
        return coord

    def read_text(self, frame: np.ndarray, *, region=None, scale: float | None = None) -> str:
        crop = crop_region(frame, region if region is not None else self.region)
        if crop is None or crop.size == 0:
            return ""
        factor = float(scale if scale is not None else self.scale)
        if factor and factor != 1.0:
            crop = cv2.resize(crop, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
        return (self._ocr_fn or self._default_ocr)(crop).strip()

    def read_text_binary(self, frame: np.ndarray, *, region=None) -> str:
        """二值化后再识别：坐标是白字+深色底，二值化能把数字保完整。

        实测不清洗时 OCR 会漏位（25687 读成 72526），二值化后位数是完整的，
        代价是逗号可能被认成点。
        """
        crop = crop_region(frame, region if region is not None else self.region)
        if crop is None or crop.size == 0:
            return ""
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        _, binary = cv2.threshold(gray, 175, 255, cv2.THRESH_BINARY)
        binary = cv2.resize(binary, None, fx=max(2.0, self.scale), fy=max(2.0, self.scale), interpolation=cv2.INTER_NEAREST)
        return (self._ocr_fn or self._default_ocr)(cv2.cvtColor(binary, cv2.COLOR_GRAY2BGR)).strip()


def reader_from_config(cfg: dict | None) -> ScreenCoordReader | None:
    """config.flight.coord_screen = {scale: 2.0}。

    精确框由检测模式在运行时锁定，不再依赖写死的 region；
    region/regions 只作可选回退。
    """
    section = (cfg or {}).get("coord_screen")
    if not section:
        return None
    if not isinstance(section, dict):
        return None
    region = section.get("region") if isinstance(section.get("region"), (list, tuple)) else None
    regions = section.get("regions") if isinstance(section.get("regions"), list) else None
    return ScreenCoordReader(
        tuple(region) if region else None,
        regions=[tuple(r) for r in (regions or [])],
        scale=float(section.get("scale", 2.0)),
    )
