# 大轻功学习：数据与流程

配套设计：[`docs/superpowers/specs/2026-11-05-flight-learning-design.md`](../superpowers/specs/2026-11-05-flight-learning-design.md)
实施计划：[`docs/superpowers/plans/2026-11-05-flight-learning.md`](../superpowers/plans/2026-11-05-flight-learning.md)

## 一集（episode）长什么样

```
data/flights/<YYYYmmdd-HHMMSS>/
  frames/0001.jpg …    320×180 JPEG，约 10fps（训练输入）
  strips/0001.jpg …    原分辨率整宽、顶部 200px（阶段字在这里，切模板/标注用）
  keys.jsonl           {"t": 1.23, "key": "space", "down": true}
  coords.jsonl         {"x": .., "y": .., "z": .., "ts": ..}  官方插件坐标
  frames.jsonl         {"idx": 1, "ts": 1790000000.12, "strip": "0001.jpg"}
  meta.json            {"frames": N, "t0": epoch, "duration": s, "fps": 10, "invalid": bool}
  stages.json          （标注后）逐帧阶段 [{idx, t, stage, seg, src, score}]
  events.json          （标注后）{summary, keys, coords, transitions}
```

- `invalid=true` 表示这集帧几乎没变化（黑屏/失焦/站着不动），训练集会自动跳过。
- 一集 = 一次轻功链（起飞 → 落地）。
- 条带只占约 25KB/帧（一集 200 帧 ≈ 5MB），换来的是「事后不用重飞就能重切模板」。

## 坐标通道（官方 Lua 插件）

坐标是**训练集非空的前提**：`FlightDataset` 在没有坐标的帧上直接跳过样本（拿不准距离/高度就不当标签）。
三条候选通道，按可行性试：

1. `config.yaml` 的 `flight.coord_file` 指向插件写出的坐标文件
2. `flight.coord_log` 指向插件日志
3. 兜底：截图里的坐标界面（精度差，只配做校验）

格式只要一行里有三个数（`x,y,z` 或 `X:1 Y:2 Z:3`）就能解析。插件具体怎么写文件取决于所选插件，实测后把路径填进配置即可。

**第三通道：截屏读坐标**（首选，实测可行）。茗伊插件「系统 → 信息显示 → 打开当前位置」会把三维坐标显示在界面上，我们只截屏 + 认字：

```yaml
flight:
  coord_screen:
    region: [2180, 240, 320, 28]   # 「当前位置」文字框的客户区矩形 [x,y,w,h]
    scale: 2.0                      # 放大后再认字，小字号更稳
```

- 只跑识别（`use_det=False`）实测 **15–20ms/次**，5–10Hz 无压力；整屏跑检测要 1 秒以上，所以**必须先把 region 裁准**；
- 认字失败返回 None，不会打断录制；
- 这条通道不读内存、不注入 DLL，只读屏幕像素。

先用这条自检：

```bash
python -m jx3auto flight --coords --seconds 5
```

打印出坐标 = 通了；`读不到坐标` = 配置里的路径还没指向真文件。

## 采集

```bash
python -m jx3auto flight --record --seconds 20
```

- 开录前有 3 秒倒计时（带提示音），**这段时间切回游戏**；
- 保持 2560×1351 全屏前台，**用真实键盘飞**（采集器读物理键状态，不是注入）；
- 结束时会自检并打印：帧 / 条带 / 按键 / 坐标 的数量，以及缺了什么。

## 阶段标注

```bash
python -m jx3auto flight --label data/flights/20261109-101500
python -m jx3auto flight --label-all
```

- 有模板时走模板匹配（毫秒级，整集几秒跑完）；
- 没模板时自动退回 OCR（约 1 秒/帧，先用 `--step 5` 抽样）；
- 产出 `stages.json` / `events.json`，并打印 `不匹配 N/M`：M 是真键按下次数，N 是没对上任何键的阶段跳变。

冷启动切模板的流程见 [`templates/flight/stage/README.md`](../../templates/flight/stage/README.md)。

## 训练

```bash
python -m jx3auto flight --train --data data/flights --out models/flight.pt
```

## 目前状态

- 已实现：坐标解析、采集器（含条带）、标注重采样、阶段字时间轴与真键对齐、数据集、模型、训练循环、执行器（含转向校验）、长距离规划、离线评估
- 2026-11-10：实机采集 29 集 / 约 7,500 样本（1,096 条按键事件），9fps、坐标覆盖 ~90%
- **2026-11-11 架构换向**（关键）：数据证明「从画面预测按键时刻」走不通——
  - 神经网络（press 二分类头）验证集 F1 只有 **0.28**，和「距上次按键 ≥1.15s 就按」这条单特征规则的 0.282 完全一样；
  - 由 320×180 缩略图认阶段的 CNN，stage_acc **0.716**，低于「永远猜二级」的 0.793 基线（阶段字在缩略图上只剩 40×7 像素，根本看不见）。
  - 结论：**时机是计时问题，状态是读字问题**，都不该交给图像模型。
- 现在的分工：
  - 状态 = `stage.py` 的金色掩膜模板 + 矩形框 OCR（读「逍遥游·鹤意二段」）
  - 时机 = `policy.py` 统计的每个（层级, 段位）中位间隔（二级各段 0.94~1.82s）
  - 执行 = `autopilot.py` 状态机：查表等待 → 按空格 → 0.6s 内校验段位是否前进，没进就重按（上限 2 次）
- 离线复放（29 集，900+ 次按键）：计划 550 / 真实 564（0.98），覆盖 63%，平均误差 **0.258s**
- 待实机：`autopilot --live --go` 接 PS/2 按键（游戏未开，尚未跑过）；起飞（双击 W）与转向还没接进状态机

## 段位映射（2026-11-12 与主人确认）

界面上的阶段字和真实段号不是一一对应，必须换算：

| 界面显示 | 实际段位 |
| --- | --- |
| 逍遥游·疾跑段 | 一级 S1 |
| 逍遥游·纵跃段 | 一级 S2 |
| 逍遥游·一段 | 一级 S3 |
| 逍遥游·二段 | 一级 S4 |
| 逍遥游·三段 | 一级 S5 |
| 逍遥游·四段 | 一级 S6 |
| 鹤意·一段 ~ 五段 | 二级 T1 ~ T5（直接对应） |

stage.parse_stage_text() 已经按这张表换算，返回的 seg 就是 S1~S6 / T1~T5。

## 采集链路（2026-11-12 打通）

- 高度：FastRecorder 抓屏线程 10fps + 2 个 OCR 线程，实测坐标 9.4Hz
- 按键：FastKeySource 200Hz 后台轮询（实测按住时长 0.1~0.7s）
- 段位：界面字识别，层级 84%、段位 60%（模板只给层级，要补 OCR 才有段位）
- 阶段字裁剪框：x 1140-1560 / y 392-445，放大 6 倍；框太宽会整体读失败
- 坐标裁剪框：x 2335 起（避开 [地图编号]），多候选带 + 逗号丢失容错
