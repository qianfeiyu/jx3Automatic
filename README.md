# jx3Automatic

剑网 3 日常自动化：**窗口截图 + 模板匹配 + 真实硬件级键鼠模拟**，把每天那些重复动作（签到、领茶饼、神行传送、登录、跑图飞行）做成一条命令。

核心难点是「剑三是高完整性进程，普通进程既点不动也敲不进去」，所以整套东西围绕两件事构建：**提权通道**（计划任务里的按键服务）和**视觉闭环**（截图识别坐标/朝向/界面）。

**PolyForm Noncommercial 1.0.0**：个人学习、研究、修改、分发都行，**禁止商业用途**（详见 `LICENSE`）。

> ⚠️ 外部模拟输入违反游戏用户协议，存在封号风险。请只用小号/测试环境验证，不要无人值守挂机，不要尝试绕过反作弊。本项目只做外部视觉与输入模拟，**不读内存、不注入 DLL、不改游戏文件**。

---

## 目录

- [能做什么](#能做什么)
- [三条基础设施](#三条基础设施)
  - [1. 提权按键服务](#1-提权按键服务)
  - [2. 坐标 OCR 通道](#2-坐标-ocr-通道)
  - [3. 朝向识别](#3-朝向识别)
- [飞行路线：录制与回放](#飞行路线录制与回放)
- [其它功能](#其它功能)
- [快速开始](#快速开始)
- [项目结构](#项目结构)
- [踩坑清单](#踩坑清单)
- [已知限制](#已知限制)

---

## 能做什么

| 功能 | 命令 | 状态 |
|---|---|---|
| 花萼楼每日签到 | `python -m jx3auto huaelou-signin` | ✅ 稳定 |
| 领每日茶饼 | `python -m jx3auto chabing` | ✅ 稳定 |
| 神行千里传送 | `python -m jx3auto shenxing --to 纯阳` | ✅ 稳定 |
| 登录到世界 | `python -m jx3auto login` | ✅ 稳定 |
| **飞行路线录制** | `python tools/route_record.py` | ✅ 可用 |
| **飞行路线回放** | `python tools/route_replay.py --route <目录>` | ✅ 实机验证 |
| 闭环飞向坐标点 | `python tools/fly_to.py --x 24719 --y 12443` | ⚠️ 能飞但落点偏差大 |

DSH 插件（`dsh-plugin/`）把签到、茶饼、探测包成了自然语言工具。

---

## 三条基础设施

### 1. 提权按键服务

剑三窗口属于高完整性进程，**普通权限发不出按键和点击**（UIPI 直接丢弃）。绕法不是每次点 UAC，而是注册一个无触发器的计划任务当常驻服务：

```
JX3-KeyServer（RunLevel=Highest、InteractiveToken、pythonw 隐藏、无触发器）
```

```bash
python tools/keyserver_ctl.py start     # 普通权限即可启停，不弹 UAC
python tools/keyserver_ctl.py status
python tools/keyserver_ctl.py stop
```

客户端（`jx3auto/features/flight/keyclient.py`）通过**命令文件**跟服务端通信：

| 动作 | 作用 |
|---|---|
| `press` / `hold` | 单键按下、按住若干毫秒 |
| `turn` | 右键拖动（微调朝向） |
| `takeoff` | 双击 W + 空格，起大轻功 |
| `descend` | 空格(T4) → Shift(T5 大幅降落) |
| `play` | **原子回放**一整条按键时间线 |
| `inject` | 回放运行中插入一次纠正按键（不打断时间线） |
| `cancel_play` | 中止正在执行的 `play` |
| `release_all` | 松开所有键 |

> 改完 `tools/key_server.py` 必须 `restart`，否则跑的还是旧代码。

### 2. 坐标 OCR 通道

游戏界面左上角有「当前坐标」，直接读它比任何视觉定位都可靠。

- 实现：`jx3auto/features/flight/coord_screen.py`，两阶段——**先检测并锁定坐标框位置，之后只做识别**；
- 多尺度（4.0/6.4/2.0）+ 二值化兜底，要求至少 17 位数字；
- 连续性校验按**时间**放宽（`allowed_z = max(25000, 120000*elapsed)`），避免人物移动时被误判为跳变；
- x/y 限定 5 位数：偶尔会把地图编号的 `1` 粘到坐标前面（`76124 → 176124`），这个范围直接挡掉。

速度：约 0.36 秒刷新一次，所以**读到的距离天然滞后约 450 单位**（≈7 尺）。

### 3. 朝向识别

小地图上的玩家箭头永远是「以玩家为中心」的固定位置，取 ROI `(134, 98, 48, 48)`，用 PCA 主轴 + 窄端指向算出朝向。

- 面积 50~150、扁平度 ≥ 2.2 才认，否则箭头会和地图线条粘成一块导致 180° 翻转；
- 罗盘方位约定：`bearing = (90 - degrees(atan2(dy, dx))) % 360`，0=北、顺时针；
- 校准偏移存在 `models/compass.json` 的 `arrow_offset`（当前 8.8°），用 `tools/align_bias.py` 做地面真值复校。

**重要**：键盘转向速率不可开环使用（同一条「按住 ] 120ms」实测 10~38°，±50%）。精确转向一律走 `align_bearing()`：按实测速率自校正、单步 ≤40°、闭环直到进容差。

---

## 飞行路线：录制与回放

### 为什么是「录制回放」而不是「闭环飞行」

闭环飞向坐标点（`fly_to.py`）能飞，但落点误差大：大轻功中途会滑行、速度不稳，靠「距目标多少尺」反推该按什么键，很难压准（实测落点偏差 50~300 尺）。

改成**把人的操作录下来再原样放一遍**：路线本身是飞过一遍、验证过落点的，回放只需要复现时间轴；再用坐标做监督、用朝向做纠偏。

### 录制

```bash
python tools/route_record.py --seconds 180 --countdown 20 --label qiqi_to_wugui
```

- 录制必须在**提权按键服务里**做——普通进程捕获不到游戏里的按键；
- 倒计时结束后响一声提示音（`SystemExclamation`，走声卡能盖过游戏音），**听到提示音再起飞**；
- 录制期间游戏必须一直前台，否则抓到的画面是别的窗口；
- 产出目录 `data/flights/route_<label>_<时间戳>/`：`keys.jsonl`（按键时间戳）、`coords.jsonl`（坐标轨迹）、`frames/`、`strips/`、`meta.json`。

### 清洗（回放时自动做）

| 步骤 | 作用 | 为什么 |
|---|---|---|
| 剔「滑行中按空格」 | 删掉 W 没按住时的空格事件 | 这种空格在回放里会触发大提升，角色窜出去再摔下来（实测差点摔死） |
| 剪站桩头 | 按「开始移动」和「第一个按键」中更早者，前移 0.15 秒 | 录制开头是站着等提示音，不算路线；前移是为了保住起手的双击 W |
| 按到达时刻剪尾 | 找到「最后一次进入终点附近」的时刻，之后全裁 | 落地后常常又走几步、还站着等很久（有段落地点后又走了 10 秒） |
| 补键松开 | 裁剪后仍按着的键补一条 `down: false` | 否则回放结束那一刻角色还在按 W 跑 |

### 回放

```bash
# 只对齐朝向，确认没问题再飞
python tools/route_replay.py --route data/flights/route_xxx --align-only

# 完整链路：校验 → 对齐 → 回放 → 落地步行 → 按 F
python tools/route_replay.py --route data/flights/route_xxx --walk-target 纯阳日常-柒柒
```

流程：

1. **起点校验**：多次采样取众数，重试 3 轮（单次 OCR 有 5% 会读歪，实测报过 10768 尺）；允许 20 尺误差；
2. **朝向对齐**：用「起飞后 1 秒、取随后 4 秒的平均位移方向」作为目标朝向——不能取第一次位移，大轻功起手是纵跃，那一下的横向分量会把方位带偏 15~19°；
3. **连续回放**：整条时间线一口气放完，**时间线不能分段**（分成小段会让客户端读坐标时把时间线「停放」，和墙上时间错位，录制里的空格就落到错误的飞行阶段）；
4. **运行中注入纠偏**：回放期间每 0.25 秒量一次横向偏离，超过 25 尺且 **W 正按住**时，往注入文件写一条转向键，服务端在按键间隙执行；
5. **落地步行**：回放落地后若离目标在 140 尺内，自动调 `goto_point` 走过去（飞不准但走能走准）；
6. **交互**：走到范围内按 `F`。

### 收尾：不要把落地动作写死在程序里

早先 v1 版在路线末尾固定补一套「空格 + 双击 W 垂直下落」，理由是录制末尾
往往是「松 W 转滑行」、角色会继续往前飘。**实测证明这套不可靠**（2026-12-02）：

- 双击 W 会进入大轻功 → **向前飞**，而不是垂直下落，结果一路飞到地图边界；
- 程序也无法判断自己此刻是「在滑行」还是「在自由落体」，按错空格反而更糟。

所以现在**默认 `--land none`**：只松手，落地动作完全按录制回放。
要自己做落地就录进路线里（落地后才松 W），末尾那段走向目标的路用
`--extra-tail` 剪掉、交给 `goto_point`。`--land vertical` 只留给特殊路线。

### 纠偏的几个关键参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--correct-at` | 25 尺 | 横向偏离超过才纠 |
| `--correct-tol` | 6° | 与「目标点方位」差多少度才纠 |
| `--ahead` | 3 秒 | 朝「当前进度 + 3 秒」的航线点飞（朝前方点比朝「此刻该在的位置」稳，后者落后时会打转） |
| 注入力度 | 半量、封顶 24° | 只补一半误差，`inject-cooldown` 默认 1.2 秒，避免一次转飞 |
| `--deviation` | 123 尺 | 横向偏离超过就中止并执行降落动作 |

**只在 W 按住时纠偏**：录制里常有松开 W 滑行的段，滑行中转向不会真正改朝向（要按一次空格重新进轻功才调整），那种时刻转向会把后续空格的时机搞乱。

### 效果（同一条 1127 尺路线）

| | 最大横向偏离 | 落点误差 |
|---|---|---|
| 不纠偏 | 49.9 尺 | 51 尺 |
| **运行中注入纠偏** | **31.0 尺** | **19.4 尺** |
| 再叠加人工校准起飞朝向 | — | **14.2 尺** |

### 路线数据格式

```
data/flights/route_<label>_<时间戳>/
  keys.jsonl    {"t": 1795617791.79, "key": "w", "down": true}
  coords.jsonl  {"x": 76124.0, "y": 63877.0, "z": 1185024.0, "ts": 1795617791.8}
  frames/       320×180（训练用）
  strips/       原分辨率顶部 200px（阶段字在这里）
  meta.json     统计与状态
```

录制数据太大（一条 1000 尺路线约 250MB 录像）**不进版本库**，`data/*` 除 `quest_targets.json` 都忽略。

### 串联成一条日常（链）

一条日常往往不止一段路线。链就是一个 JSON（`data/chains/<名字>.json`）：

```json
{
  "name": "抄碑文",
  "steps": [
    {"route": "route_chaobeiwen_1126-235405", "walk_target": "抄碑文-任务点", "wait_s": 15},
    {"route": "route_beiwen_back_1126-235641", "walk_target": "纯阳日常-柒柒"}
  ]
}
```

```bash
python tools/route_chain.py --list
python tools/route_chain.py --chain chaobeiwen --dry-run
python tools/route_chain.py --chain chaobeiwen
python tools/route_chain.py --chain chaobeiwen --from 2    # 从第 2 步接着跑
```

每一步做三件事：**回放路线 → 落地走到 `walk_target` 并按 F → 等 `wait_s` 秒**。
`wait_s` 专门留给进度条、读条、对话这类「不是按键但需要时间」的交互
（抄碑文正式抄写有 10 秒进度条，但游戏内计时偏慢，那一步给 15 秒）。

### 现有路线

| 路线 | 长度 | 回放时长 | 起点误差 | 终点误差 |
|---|---|---|---|---|
| 柒柒 → 碑文 | 160 尺 | 8.3 秒 | 1.3 尺 | — |
| 碑文 → 柒柒 | 178 尺 | 11.7 秒 | 0.0 尺 | 0.7 尺 |
| 喂乌龟点 → 柒柒 | 1127 尺 | 42.5 秒 | 3.5 尺 | 1.0 尺 |
| 柒柒 → 喂乌龟点 | 1126 尺 | 45.0 秒 | 0.5 尺 | 2.1 尺 |

目标点表在 `data/quest_targets.json`，`goto_point --target <名字>` 直接按名字走。

---

## 地面避障（网格 + A*）

走路不是「朝目标直线冲」——剑三里墙、箱子、台阶到处是，直冲必然卡住。
这套东西靠**撞墙建图**来绕路，不需要识别图像：

```
5 尺一格（325 单位）的局部网格
  未知格 = 可走（我们只见过身边一小片，不能把没走过的当墙）
  撞住   = 把「正前方那一格」标成墙
  走一步掉太多 z = 标成危险格（悬崖，掉下去会死）
  ↓
A*（8 方向 + octile 启发）重新规划 → 接着走
```

**脱困顺序**（标墙之外仍先试物理手段）：

| 顺序 | 动作 | 适用 |
|---|---|---|
| 1 | 按住 W + 空格 **跳** | 台阶、矮箱 |
| 2 | 空中再补一下空格（**二段跳**） | 更高的杂物 |
| 3 | 退一步 | 贴墙太近 |
| 4 | 侧移 55° | 真的绕不过去 |

**记忆化**：撞出来的墙存到 `data/nav/learned.json`，下次同一片区域直接绕开；
`--fresh` 可以忽略记忆重来。学到就存，中途放弃也不白撞。

> 记忆不会过期：**NPC 和玩家没有碰撞箱、可以直接穿过去**，所以能撞住的只有地形和物件，
> 它们不会变。反过来也成立——「撞住了」一定是地形问题，不是被别的角色挡了。

```bash
python tools/goto_point.py --target 若兰梳妆盒-A                    # 用记忆
python tools/goto_point.py --target 若兰梳妆盒-A --fresh            # 从空图开始
python tools/goto_point.py --target 若兰梳妆盒-A --via 若兰院-缺口   # 直走不通才绕中间点
```

模块在 `jx3auto/features/nav/`：`grid.py`（网格地图）、`astar.py`（A* + 路径简化）、
`plan.py`（选航点、标哪一格）。这三块是纯逻辑，有 15 项单测覆盖（留缺口的墙、
凹形陷阱、被围死的目标、标墙不能封死自己）。

## 其它功能

### 花萼楼签到

```bash
python -m jx3auto huaelou-signin --dry-run
python -m jx3auto huaelou-signin
```

右上角灯笼 → 校验「花萼楼」标题 → 点签筒 → 等结果面板「确定」→ 点右上角 X 关闭。

健壮性配置：`entry_retries`（灯笼第一下常被焦点吃掉）、`draw_threshold`（签筒模板 0.80）、`close_region`（只在标题附近找 X）、`close_fallback_esc`、`signed_template`（已签到时签筒会被运签展示替代）。

### 每日茶饼

```bash
python -m jx3auto chabing
```

随机等 0~5 秒 → 关登录弹窗 → 悬浮右下角「角色」图标 → 点「红尘侠影」 → 点「每日茶饼」 → 关面板。

> 游戏会过滤注入的**键盘**（`Ctrl+C`、`ESC` 用 SendInput/PostMessage 都不生效），但**鼠标点击一直有效**。所以这类模块一律走鼠标点 UI。

### 神行千里

```bash
python -m jx3auto shenxing --to 纯阳
```

点技能栏第一个图标 → 搜索框输入地名（`WM_CHAR` 投递，绕过被过滤的键盘）→ 点第一项 → 点传送点（如太极广场）→ 等读条。

坑：**不用地图坐标选地点**（地图会记住上次缩放/平移，坐标会漂）；15 分钟冷却时点传送点会弹「消耗并神行」，模块命中这个界面就停下并提示，不替你花道具。

### 登录到世界

```bash
python -m jx3auto login
```

启动器 →（有更新则通报后结束）→ 点「开始游戏」→ 登录页投递密码 → 选角 → 进世界 → 关热点推送。

坑：启动器 `SeasunGame.exe` 声明了 `requireAdministrator`，双击会弹 UAC 谁都点不到——冷启动由计划任务 `JX3-Login` 直接拉起。

账号密码写 `config.local.yaml`（已 gitignore），模板见 `config.local.yaml.example`。

---

## 快速开始

```powershell
# 1. 依赖
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 2. 配置
copy config.local.yaml.example config.local.yaml   # 填账号密码

# 3. 一次性注册计划任务（管理员终端）
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\setup_tasks.ps1

# 4. 环境自检
.\.venv\Scripts\python.exe -m jx3auto doctor
.\.venv\Scripts\python.exe -m jx3auto capture --grid
```

前提：游戏 **2560×1351 全屏**、在前台；截图必须走 `JX3_CAPTURE_METHOD=screen`（剑三的 `PrintWindow` 返回全黑）。

---

## 提交前体检

推代码前跑一遍，防止「该忽略的没忽略、该入库的没入库、密钥漏了」：

```bash
python tools/check_repo.py            # 报告（有问题返回 1）
python tools/check_repo.py --strict   # 警告也算失败，可挂 pre-commit
```

它检查五件事：

| 检查 | 说明 |
|---|---|
| 不该入库却被跟踪 | `.venv/`、`debug/`、`data/flights/`、`config.local.yaml`、`*.log` |
| 运行必需却没入库 | `data/quest_targets.json` 这类——功能代码在库里、目标点表却不在，别人 clone 下来直接跑不动 |
| 疑似密钥 | 扫 `password = "..."` 这类赋值；空值和占位符（`你的密码`、`***`）不算 |
| 大文件 | 默认超过 5MB 报告（GitHub 单文件 100MB 是硬限） |
| 工作区状态 | 未提交改动、未跟踪的新文件 |

想让它每次提交自动跑，把这个写成 git hook：

```bash
echo 'python tools/check_repo.py --strict' > .git/hooks/pre-commit
chmod +x .git/hooks/pre-commit
```

## 项目结构

```
jx3auto/
  core/                 通用能力
    window.py           窗口查找、DWM 物理客户区、前台
    capture.py          截图（screen / PrintWindow）
    vision.py           模板匹配、NMS、区域匹配
    input.py            SendInput 键鼠
    ps2.py              InpOut32 直写 PS/2（真实硬件按键，能过游戏过滤）
    session.py          GameSession：抓图 + 按客户区坐标点击
    config.py           config.yaml
  features/
    popups.py           跨功能共用：关登录弹窗
    huaelou/            花萼楼签到
    chabing/            每日茶饼
    shenxing/           神行千里
    login/              登录到世界
    flight/
      coord_screen.py   坐标 OCR 通道（检测+锁定 → 只识别）
      coords.py         CoordTracker（最新值 + 速度闸门）、CoordLogger
      arrow_heading.py  小地图箭头 → 朝向
      align.py          align_bearing：闭环转向（Turner 自校正速率）
      keyclient.py      按键服务客户端（press/turn/play/inject/descend…）
      replay.py         路线回放核心：时间线、轨迹、纠偏几何、清洗
      cruise.py         大轻功阶段机（T1~T5）
      fly_to.py 相关    闭环飞向坐标点（实验）
tools/
  key_server.py         提权按键服务（常驻计划任务）
  keyserver_ctl.py      启停/状态
  route_record.py       录制路线
  route_replay.py       回放路线（校验/对齐/纠偏/步行/交互）
  goto_point.py         按目标点名走过去
  fly_to.py             闭环飞向坐标
  align_probe.py        朝向/转向速率标定
  align_bias.py         罗盘偏差地面真值标定
  setup_keyserver_task.ps1  注册按键服务任务（注意：必须 UTF-8 BOM）
data/
  quest_targets.json    目标点表（进库）
  flights/              录制路线（不进库）
models/compass.json     罗盘偏移校准
dsh-plugin/             DSH 插件（签到/茶饼/探测）
```

---

## 踩坑清单

按时间顺序，都是实机踩出来的：

1. **UIPI**：普通进程发的按键/点击被丢弃，必须走提权计划任务；
2. **`PrintWindow` 全黑**：截图只能走桌面抓取，且游戏必须前台；
3. **`.ps1` 带中文必须存 UTF-8 BOM**，否则 PowerShell 5.1 按 GBK 解码直接解析失败；
4. **`Register-ScheduledTask` 的 `-Trigger Once` 在本机返回 null**，注册时不要传触发器；
5. **键盘转向速率 ±50%**，开环定时必错，一律闭环；
6. **小地图箭头会和地图线条粘连**，不按面积/扁平度过滤会偶发 180° 翻转；
7. **坐标 OCR 约 5% 单点读歪**（`25078 → 125078`），必须多重采样 + 时间感知的连续性校验；
8. **大轻功起手是纵跃**，用第一次位移算朝向会偏 15~19°，要等 1 秒再取 4 秒平均方向；
9. **录制里「滑行中按空格」在回放时会触发大提升**，必须剔掉（否则可能摔死）；
10. **回放不能分段**：客户读坐标时时间线会「停放」，和墙上时间错位后空格落到错误阶段；
11. **回放被中止后必须能取消 `play`**，否则服务端会把剩下几十秒的按键全按完；
12. **落地点和终点差十几二十尺很正常**，最后一段交给步行（`goto_point` 有「撞住→退一步→侧移」的绕障逻辑）。

---

## 已知限制

- 采集依赖窗口可见；全屏游戏必须在前台，最小化会失败；
- 模板与 2560×1351 布局绑定，换分辨率/UI 缩放要重裁；
- **飞行中无法避障**：坐标只能告诉你「偏了」，不能告诉你「前面有房子」。可行做法是把落点选在开阔处，最后一段用**地面避障**走过去（网格 + A*，见上）；
- 地面避障是「撞了才知道」：首次经过某片区域会撞几下、慢一些，之后有记忆就快了；
- 键盘最小步进 22ms ≈ 9~10°，所以起飞朝向自带 ±5° 量化抖动，靠空中纠偏消化；
- 录制路线与人绑定（人的手感、当时的天气/地形），换场景要重录。
