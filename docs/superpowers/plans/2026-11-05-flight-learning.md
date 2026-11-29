# 大轻功自主学习 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让角色能从人类示教里学会大轻功飞行——短距离一段弧线、长距离多段连飞，最终能自主飞到任意目标。

**Architecture:** 先建一条「采集 → 标注 → 训练 → 在线执行」的模仿学习流水线（行为克隆：小 CNN + 结构化状态 → 动作/时机/转向三头），再用标定出的分段运动学做长距离规划；执行时落地交给现有 `nav` 判定与 F 交互。

**Tech Stack:** Python 3.12、PyTorch 2.6（cu124，装在 `E:\AIWorkTool\pylibs`）、OpenCV、numpy、scipy、rapidocr、现有 `jx3auto` 的采集/PS2/Interception 封装。

**Spec:** `docs/superpowers/specs/2026-11-05-flight-learning-design.md`

## Global Constraints

- Python 3.12（`.venv`），大件依赖在 `E:\AIWorkTool\pylibs`（venv 里已有 `aiworktool.pth` 指向它）
- 游戏必须 2560×1351 全屏前台，采集用 `JX3_CAPTURE_METHOD=screen`
- 键盘一律走 PS/2 注入（`jx3auto/core/ps2.py`），空格按住需 ~150ms 才生效
- 鼠标转向走 Interception（`jx3auto/core/interception_mouse.py`），偶发失效，必须校验重发
- 不读内存、不注入 DLL、不改游戏文件；坐标只来自官方 Lua 插件
- 一集 = 一次轻功链（起飞 → 落地）
- 数据目录 `data/flights/<时间戳>/`，不进版本库（`.gitignore` 增加 `data/`）

## Review Focus

- **转向失效**：右键拖动在剑三偶发无效（同参数有时转有时不转）。合理预期：转向动作后读回角度/坐标，没变就重发，最多 3 次，仍失败则落地后重转。
- **阶段字被遮挡**：节日横幅与飞行特效会盖住顶部金色阶段字。合理预期：真键是主标签，阶段字缺失/遮挡只影响校验，不影响数据可用。
- **采集时失焦/黑屏**：游戏窗口被别的窗口盖住或失焦时截图为黑或静止。合理预期：采集器检测到帧几乎无变化或全黑，就把该集标记为 invalid，训练集排除。
- **坐标丢点/延迟**：插件坐标可能 10~30Hz 且有缺帧。合理预期：按时间戳插值，缺失超过 500ms 的区间标记 unknown，不参与轨迹标签。
- **落点误判**：高度接近地面时可能还在空中或以技能姿态悬停。合理预期：落地判定 = z 接近地面且连续稳定 ≥0.5s，且轻功阶段字消失。

---

### Task 0: 初始化版本库

**Files:**
- Modify: `.gitignore`

- [ ] **Step 1: 初始化 git（若尚无 .git）**

```bash
cd /f/work/jx3Automatic && git init && git add -A && git commit -m "chore: initial commit"
```

- [ ] **Step 2: 忽略数据与产物**

把 `data/` 加进 `.gitignore`（`debug/` 已有）。

- [ ] **Step 3: 提交**

```bash
git add .gitignore && git commit -m "chore: ignore flight data"
```

---

### Task 1: 坐标通道（官方插件）

**Files:**
- Create: `jx3auto/features/flight/__init__.py`
- Create: `jx3auto/features/flight/coords.py`
- Test: `tests/flight/test_coords.py`

**Interfaces:**
- Produces: `read_coords(frame=None) -> Coord | None`，`Coord = NamedTuple(x: float, y: float, z: float, ts: float)`
- Produces: `class CoordLogger`，`run_once() -> Coord | None`、`start(path: Path)`、`stop()`
- Produces: `parse_coord_line(text: str) -> Coord | None`（纯解析，便于单测）

- [ ] **Step 1: 写解析测试**

```python
def test_parse_coord_line_variants():
    assert parse_coord_line("X:123.4 Y:-45.6 Z:78.9") == Coord(123.4, -45.6, 78.9, ANY)
    assert parse_coord_line("123.4,-45.6,78.9") is not None
    assert parse_coord_line("no numbers here") is None
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/flight/test_coords.py -v` → FAIL（模块不存在）

- [ ] **Step 3: 实现 `parse_coord_line` 与三种通道探测**

```python
def read_coords(frame=None) -> Coord | None: ...
```
内部按优先级尝试：① 插件写出的文件（`config.flight.coord_file`）；② 屏幕坐标叠加区域 OCR；③ 聊天日志文件。先实现 ① + ③（无需 OCR），② 留 `NotImplementedError` 注释。

- [ ] **Step 4: 运行测试并补一个"文件通道"集成测试**

用一个临时文件写一行坐标，`read_coords()` 应读到；文件不存在返回 None。

- [ ] **Step 5: 实机验证（手动）**

在游戏里打开插件，确认 `python -m jx3auto flight --coords` 能按 ~10Hz 打印坐标；把结果写进 `docs/flight/coord-channel.md`。

- [ ] **Step 6: 提交**

```bash
git add jx3auto/features/flight tests/flight && git commit -m "feat(flight): coord channel"
```

---

### Task 2: 采集器

**Files:**
- Create: `jx3auto/features/flight/recorder.py`
- Modify: `jx3auto/commands/flight.py`（新增）
- Test: `tests/flight/test_recorder.py`

**Interfaces:**
- Consumes: `read_coords()`（Task 1）
- Produces: `class FlightRecorder`，`start(out_dir: Path)`、`stop() -> EpisodeMeta`
- Produces: 每集目录结构 `frames/0001.jpg`（480×253）、`coords.jsonl`、`keys.jsonl`、`meta.json`
- Produces: `keys.jsonl` 行 `{"t": float, "key": "space|w|shift|lbutton|rbutton", "down": bool}`

- [ ] **Step 1: 写测试（用注入的假采集源/假键盘源）**

```python
def test_recorder_writes_episode(tmp_path, fake_capture, fake_keys):
    rec = FlightRecorder(capture=fake_capture, keys=fake_keys, coords=fake_coords, fps=10)
    meta = rec.start(tmp_path / "ep")
    fake_capture.advance(2.0); fake_keys.add(1.0, "space", True)
    rec.stop()
    assert (tmp_path / "ep" / "frames").is_dir()
    assert len(list((tmp_path/"ep"/"frames").glob("*.jpg"))) >= 15
    assert any('"space"' in l for l in open(tmp_path/"ep"/"keys.jsonl", encoding="utf-8"))
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/flight/test_recorder.py -v` → FAIL

- [ ] **Step 3: 实现采集循环**

后台线程：按 `fps` 抓帧（`grab_window` → resize 480×253 → JPEG）、按 50ms 轮询 `GetAsyncKeyState` 记键、按 100ms 取坐标写 jsonl。

- [ ] **Step 4: 运行测试通过**

- [ ] **Step 5: 加"黑屏/静止"检测**

每集结束时算帧差中位数；< 阈值则 `meta.invalid = true`。加单测：给假采集源输出全黑帧，`meta["invalid"] is True`。

- [ ] **Step 6: CLI 与实机冒烟**

`python -m jx3auto flight --record --seconds 20`：录一段，检查帧数、键数、坐标数。

- [ ] **Step 7: 提交**

---

### Task 3: 标注与对齐

**Files:**
- Create: `jx3auto/features/flight/label.py`
- Test: `tests/flight/test_label.py`

**Interfaces:**
- Consumes: episode 目录（Task 2）
- Produces: `label_episode(ep_dir: Path) -> dict`，输出 `events.json`（真键事件 + 对齐后的坐标轨迹）与 `stages.json`（阶段字时间轴，校验用）
- Produces: `align_coords(coords: list[Coord], t0: float, t1: float, hz: float) -> list[Coord]`（插值，缺失 >500ms 返回 None 段）

- [ ] **Step 1: 写 `align_coords` 测试**

```python
def test_align_resamples_and_marks_gap():
    cs = [Coord(0,0,0,1.0), Coord(0,0,0,1.1), Coord(0,0,0,2.0)]
    out = align_coords(cs, 1.0, 2.0, hz=10)
    assert out[0].x == 0
    assert any(c is None for c in out[10:])  # 1.1~2.0 的缺口
```

- [ ] **Step 2: 运行确认失败 → 实现 → 通过**

- [ ] **Step 3: 阶段字时间轴**

`read_stages(frames) -> list[{t, stage}]`：顶部条带模板匹配 4 个阶段（用 `qinggong` 里已有阶段名），OCR 兜底；与真键事件比对输出 `stage_mismatch` 计数。

- [ ] **Step 4: 测试阶段对齐**

用两帧合成图（阶段字前后不同）断言阶段跳变时刻与提供的键时刻差 < 100ms。

- [ ] **Step 5: 提交**

---

### Task 4: 数据集

**Files:**
- Create: `jx3auto/features/flight/dataset.py`
- Test: `tests/flight/test_dataset.py`

**Interfaces:**
- Produces: `class FlightDataset(torch.utils.data.Dataset)`，`__getitem__ -> (image: FloatTensor[3,180,320], state: FloatTensor[8], action: int, time_to_next: float)`
- Produces: `split_episodes(eps: list[Path], val_ratio=0.2, seed=0) -> (train, val)`（按 episode 分）

- [ ] **Step 1: 写测试：构造两个假 episode**

断言：总样本数 = 帧数；同一 episode 不会同时出现在 train 和 val；state 维度 8。

- [ ] **Step 2: 运行确认失败 → 实现 → 通过**

- [ ] **Step 3: state 构造**

8 维 = [距离归一化, 箭头角 sin, cos, 高度变化率, 阶段 onehot(5)] 前先做 `[0,1]` 归一化并写清常量。

- [ ] **Step 4: 提交**

---

### Task 5: 模型

**Files:**
- Create: `jx3auto/features/flight/model.py`
- Test: `tests/flight/test_model.py`

**Interfaces:**
- Produces: `class FlightNet(nn.Module)`，`forward(x_img, x_state) -> (logits_action: [B,4], t_next: [B,1], logits_turn: [B,2])`

- [ ] **Step 1: 写 shape 测试**

```python
def test_shapes():
    m = FlightNet()
    a, t, tr = m(torch.zeros(2,3,180,320), torch.zeros(2,8))
    assert a.shape == (2,4) and t.shape == (2,1) and tr.shape == (2,2)
```

- [ ] **Step 2: 失败 → 实现（3 层 conv + 1 全连接干 + 3 头）→ 通过**

- [ ] **Step 3: 过拟合测试**

20 个随机样本，训练 50 步后 loss < 0.1（证明可学习）。

- [ ] **Step 4: 提交**

---

### Task 6: 训练脚本

**Files:**
- Create: `jx3auto/features/flight/train.py`
- Test: `tests/flight/test_train.py`

**Interfaces:**
- Produces: `train_one_epoch(model, loader, opt, device) -> dict[str, float]`
- Produces: CLI `python -m jx3auto flight --train --data data/flights --out models/flight.pt`

- [ ] **Step 1: 测试：小数据集 1 epoch 后 loss 有限且 < 初始**

- [ ] **Step 2: 实现训练循环（CE + MSE，混合精度，clamp time 目标到 [0,2]）→ 通过**

- [ ] **Step 3: 保存 checkpoint（含 state 归一化常量）**

- [ ] **Step 4: 提交**

---

### Task 7: 执行器

**Files:**
- Create: `jx3auto/features/flight/pilot.py`
- Test: `tests/flight/test_pilot.py`

**Interfaces:**
- Consumes: `FlightNet`（Task 5）、`ps2.Ps2Keyboard`、`interception_mouse.InterceptionMouse`、`coords.read_coords`
- Produces: `class Pilot`，`step(frame) -> Action`；`run_until_landed(max_sec=15) -> bool`
- Produces: `turn_by_deg(mouse, coords, deg) -> bool`（带校验重发）

- [ ] **Step 1: 测试：脚本化假模型 + 假键盘**

给一个固定输出序列的假模型，断言发出的按键序列符合预期；给转向失败的假 mouse，断言 `turn_by_deg` 重试 3 次后返回 False。

- [ ] **Step 2: 实现状态机（起飞 → 模型动作 → 落地判定）→ 通过**

- [ ] **Step 3: 落地判定单测**

z 稳定 0.5s + 阶段消失 → True；z 抖动 → False。

- [ ] **Step 4: 实机冒烟（50 尺航线，人工在位）**

- [ ] **Step 5: 提交**

---

### Task 8: 长距离规划

**Files:**
- Create: `jx3auto/features/flight/planner.py`
- Test: `tests/flight/test_planner.py`

**Interfaces:**
- Produces: `SegmentParams(h_forward: float, h_rise: float, h_time: float)`
- Produces: `plan_hops(total_dist: float, params: SegmentParams, max_hops=8) -> list[float]`（每跳目标距离）
- Produces: `calibrate(episodes: list[Path]) -> SegmentParams`（从坐标轨迹回归每段前进距离/爬升/时长）

- [ ] **Step 1: 测试 `plan_hops`**

```python
def test_plan_hops_sums_to_total():
    p = SegmentParams(80.0, 20.0, 3.0)
    assert abs(sum(plan_hops(300, p, max_hops=8)) - 300) < 1e-6
```

- [ ] **Step 2: 失败 → 实现 → 通过**

- [ ] **Step 3: `calibrate` 测试（合成轨迹）**：给定已知参数生成的轨迹，回归误差 < 15%。

- [ ] **Step 4: 提交**

---

### Task 9: 评估与验收

**Files:**
- Create: `jx3auto/features/flight/evaluate.py`
- Test: `tests/flight/test_evaluate.py`

**Interfaces:**
- Produces: `offline_metrics(preds, targets) -> dict`（action_acc、time_mae、time_p90）
- Produces: `landing_error(episode: Path) -> float`（落点与目标坐标距离，尺）

- [ ] **Step 1: 测试 `offline_metrics` 已知输入输出**

- [ ] **Step 2: 实现 → 通过**

- [ ] **Step 3: `landing_error` 用合成 episode 测**

- [ ] **Step 4: 提交**

---

### Task 10: 文档与开源整理

**Files:**
- Modify: `README.md`
- Create: `docs/flight/README.md`（数据格式、坐标通道、复现步骤）

- [ ] **Step 1: 写数据格式文档**（episode 目录、jsonl 字段、坐标通道）

- [ ] **Step 2: README 增加「大轻功学习」一节**（目标、现状、如何贡献录屏数据）

- [ ] **Step 3: 提交**

---

## Self-Review

- **Spec coverage**：坐标真值（T1）、采集（T2）、标注（T3）、数据/模型/训练（T4-T6）、转向与执行（T7）、长距离（T8）、验收（T9）、开源（T10）——设计文档 §6/§7 的每条都有对应任务；阶段字兜底在 T3；插件坐标在 T1。
- **类型一致性**：`Coord`（T1）贯穿 T2/T3/T8/T9；`Action` 在 T7 定义、T5 的 4 类动作头与之对齐（space/shift/turn_left/turn_right——T5 的 4 类需与 T7 的 Action 枚举一致，实施时以 T7 为准）。
- **比例**：任务覆盖到"可独立测试"，未写具体函数体。
