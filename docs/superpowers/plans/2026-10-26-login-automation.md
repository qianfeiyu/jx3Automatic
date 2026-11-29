# 剑三登录自动化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use subagent-driven-development (recommended) or executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一条命令把人物从「游戏没开」送到「站在世界里」（HUD 灯笼图标可见），异常时停下来并说清楚。

**Architecture:** 在现有 `jx3auto` 里新增 `features/login` 子包：`decide.py` 是纯函数状态判定（可单测），`launcher.py` / `loginform.py` / `charselect.py` 各管一个窗口阶段，`task.py` 负责编排并把结果写成 `ok / queue_wait / stopped`。底层新增两个能力：`core/input.py` 的窗口消息投递（键盘注入被游戏过滤，实测 `WM_CHAR` 有效）、`core/config.py` 的 `config.local.yaml` 深合并（凭据不进主配置）。

**Tech Stack:** Python 3.12（项目 .venv）、pywin32、OpenCV、mss、PyYAML、pytest（新增，仅开发用）

**Spec:** `docs/superpowers/specs/2026-10-26-login-design.md`

## Global Constraints

- 只跑在 Windows；输入必须是外部模拟（SendInput / PostMessage），**不注入 DLL、不加驱动、不读游戏内存**
- 目标客户区尺寸 **2560×1351**；尺寸不符时存图并明确报错，不做多尺度兜底
- 运行期依赖不新增（现为 opencv-python-headless、numpy、pillow、mss、pywin32、PyYAML）
- 凭据只存 `config.local.yaml`，该文件进 `.gitignore`；任何日志/截图不得出现密码
- 所有改动走现有分层：`core/` 通用能力、`features/<名字>/` 业务、`commands/debug.py` 调试命令
- 统一结果对象 `core.run.TaskResult`，截图落 `debug/runs/<时间戳>_login/`

## Review Focus

1. **密码里的非小写字符**（大写、数字、标点）——投递的是字符码不是按键码，`A` 与 `a` 必须都正确
2. **密码框里已有内容**（上次残留/预填）——投递前必须清空，否则密码变成「旧+新」
3. **启动器藏在托盘**（`IsWindowVisible=0`，实测出现过）——不 `ShowWindow` 就永远等不到「开始游戏」
4. **重复调用**（已经在世界里）——必须直接返回「已经在游戏里」，不能又点一次「开始游戏」
5. **排队 / 加载慢**——2 分钟没进世界要返回 `queue_wait`；`--resume` 绝不能再点任何按钮
6. **分辨率或窗口尺寸变化**——先 assert 客户区，不符就报错留图，不能硬匹配

---

### Task 1: 测试基础设施 + 配置合并

**Files:**
- Create: `requirements-dev.txt`、`pytest.ini`、`tests/__init__.py`
- Modify: `jx3auto/core/config.py`
- Test: `tests/test_config.py`

**Interfaces:**
- Produces: `load_config(path: str | Path, local_path: str | Path | None = None) -> dict[str, Any]` —— 读主配置，若同目录存在 `config.local.yaml`（或显式 `local_path`）则深合并覆盖；缺省不报错。

- [ ] **Step 1: 装测试工具**

Run: `.\.venv\Scripts\python.exe -m pip install pytest`
Expected: `Successfully installed pytest-...`

`requirements-dev.txt` 写 `pytest>=8`；`pytest.ini` 写 `[pytest]` + `testpaths = tests`。

- [ ] **Step 2: 写失败的测试** `tests/test_config.py`

```python
from pathlib import Path
from jx3auto.core.config import load_config, deep_merge

def test_deep_merge_overrides_nested_keys():
    base = {"login": {"account": "a", "timeouts": {"queue_s": 120}}}
    local = {"login": {"password": "p", "timeouts": {"queue_s": 60}}}
    merged = deep_merge(base, local)
    assert merged["login"]["account"] == "a"
    assert merged["login"]["password"] == "p"
    assert merged["login"]["timeouts"]["queue_s"] == 60

def test_load_config_without_local_file(tmp_path: Path):
    (tmp_path / "config.yaml").write_text("login:\n  account: a\n", encoding="utf-8")
    assert load_config(tmp_path / "config.yaml")["login"]["account"] == "a"

def test_load_config_merges_local_file(tmp_path: Path):
    (tmp_path / "config.yaml").write_text("login:\n  account: a\n  password: old\n", encoding="utf-8")
    (tmp_path / "config.local.yaml").write_text("login:\n  password: new\n", encoding="utf-8")
    cfg = load_config(tmp_path / "config.yaml")
    assert cfg["login"]["password"] == "new"
    assert cfg["login"]["account"] == "a"
```

- [ ] **Step 3: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_config.py -v`
Expected: FAIL（`ImportError: cannot import name 'deep_merge'`）

- [ ] **Step 4: 实现**

`core/config.py` 增加 `deep_merge(base: dict, override: dict) -> dict`（dict 递归、其余直接覆盖，返回新 dict，不改入参），`load_config` 增加可选 `local_path`，缺省取主配置同目录的 `config.local.yaml` 且 `is_file()` 才合并。

- [ ] **Step 5: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_config.py -v`
Expected: 3 passed

```bash
git add requirements-dev.txt pytest.ini tests/ jx3auto/core/config.py
git commit -m "feat(config): merge config.local.yaml over config.yaml"
```

---

### Task 2: 窗口消息输入原语

**Files:**
- Modify: `jx3auto/core/input.py`
- Test: `tests/test_input_post.py`

**Interfaces:**
- Produces:
  - `char_codes(text: str) -> list[int]` —— 每个字符的 `WM_CHAR` wParam（`ord(ch)`），纯函数
  - `post_char(hwnd: int, ch: str, delay_ms: int = 60) -> None`
  - `post_text(hwnd: int, text: str, delay_ms: int = 60) -> None`
  - `post_backspace(hwnd: int, count: int, delay_ms: int = 40) -> None`
  - 常量 `WM_CHAR = 0x0102`、`WM_KEYDOWN = 0x0100`、`VK_BACK = 0x08`

- [ ] **Step 1: 写失败的测试** `tests/test_input_post.py`

```python
import jx3auto.core.input as inp

def test_char_codes_keeps_case_and_symbols():
    assert inp.char_codes("Ab1!") == [65, 98, 49, 33]

def test_char_codes_rejects_empty():
    assert inp.char_codes("") == []

def test_post_text_posts_one_message_per_char(monkeypatch):
    sent = []
    monkeypatch.setattr(inp, "post_char", lambda hwnd, ch, delay_ms=60: sent.append((hwnd, ch)))
    inp.post_text(0x1234, "ab1", delay_ms=0)
    assert sent == [(0x1234, "a"), (0x1234, "b"), (0x1234, "1")]

def test_post_backspace_posts_keydown_count_times(monkeypatch):
    sent = []
    monkeypatch.setattr(inp.user32, "PostMessageW", lambda hwnd, msg, wp, lp: sent.append((msg, wp)))
    inp.post_backspace(0x1234, 3, delay_ms=0)
    assert sent == [(inp.WM_KEYDOWN, inp.VK_BACK)] * 3
```

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_input_post.py -v`
Expected: FAIL（`AttributeError: module ... has no attribute 'char_codes'`）

- [ ] **Step 3: 实现**

`post_char` 用 `user32.PostMessageW(hwnd, WM_CHAR, ord(ch), 1)`；`post_text` 逐字符调用；`post_backspace` 逐次 `WM_KEYDOWN` + `VK_BACK`（实测有效）；每次之间 `time.sleep(delay_ms/1000)`（`delay_ms=0` 时不睡，保证测试快）。

- [ ] **Step 4: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_input_post.py -v`
Expected: 4 passed

```bash
git add jx3auto/core/input.py tests/test_input_post.py
git commit -m "feat(input): post WM_CHAR text and backspace to a window"
```

---

### Task 3: 密码框圆点计数

**Files:**
- Modify: `jx3auto/core/vision.py`
- Test: `tests/test_vision_dots.py`

**Interfaces:**
- Produces: `count_dots(image: np.ndarray, box: tuple[int,int,int,int], min_area: int = 8, brightness: int = 150) -> int` —— 数框内「亮色小圆点」个数；无点返回 0。

- [ ] **Step 1: 写失败的测试** `tests/test_vision_dots.py`

```python
import numpy as np
import jx3auto.core.vision as vision

def _frames(dots: int):
    img = np.full((80, 400, 3), 20, dtype=np.uint8)
    for i in range(dots):
        cx = 30 + i * 18
        cv2.circle(img, (cx, 40), 5, (245, 245, 245), -1)
    return img

def test_counts_zero_dots():
    assert vision.count_dots(_frames(0), (0, 0, 400, 80)) == 0

def test_counts_six_dots():
    assert vision.count_dots(_frames(6), (0, 0, 400, 80)) == 6

def test_ignores_noise_below_min_area():
    img = _frames(2)
    cv2.circle(img, (300, 40), 1, (245, 245, 245), -1)
    assert vision.count_dots(img, (0, 0, 400, 80), min_area=8) == 2
```

（文件顶部 `import cv2`。）

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_vision_dots.py -v`
Expected: FAIL（`no attribute 'count_dots'`）

- [ ] **Step 3: 实现**

灰度 → `threshold(brightness, 255)` → `connectedComponentsWithStats` → 统计 `area >= min_area` 且宽高比接近 1 的连通域个数。

- [ ] **Step 4: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_vision_dots.py -v`
Expected: 3 passed

```bash
git add jx3auto/core/vision.py tests/test_vision_dots.py
git commit -m "feat(vision): count password dots for input verification"
```

---

### Task 4: 阶段判定纯函数

**Files:**
- Create: `jx3auto/features/login/__init__.py`、`jx3auto/features/login/decide.py`
- Test: `tests/test_login_decide.py`

**Interfaces:**
- Produces:
  - `Observation`（frozen dataclass）：`launcher_visible: bool`、`start_button: bool`、`updating: bool`、`login_form: bool`、`char_select: bool`、`hud: bool`、`error: str | None`（`"already_online" | "disconnected" | "maintenance" | None`）、`queue_elapsed_s: float`
  - `Budgets`（frozen dataclass）：`queue_s: float = 120.0`
  - `Decision`（frozen dataclass）：`action: str`、`reason: str`
  - `decide(obs: Observation, budgets: Budgets) -> Decision`，`action` 取值：
    `"done" | "stop" | "queue_wait" | "launch_launcher" | "show_launcher" | "click_start" | "wait_update" | "fill_form" | "click_login" | "pick_character" | "enter_game"`

- [ ] **Step 1: 写失败的测试** `tests/test_login_decide.py`

```python
from jx3auto.features.login.decide import Budgets, Observation, decide

def obs(**kw):
    base = dict(launcher_visible=False, start_button=False, updating=False,
                login_form=False, char_select=False, hud=False, error=None,
                queue_elapsed_s=0.0)
    base.update(kw)
    return Observation(**base)

def test_hud_means_done_first():
    assert decide(obs(hud=True, login_form=True), Budgets()).action == "done"

def test_error_stops_immediately():
    d = decide(obs(error="already_online", hud=False), Budgets())
    assert d.action == "stop" and "already_online" in d.reason

def test_no_launcher_visible_launches_it():
    assert decide(obs(), Budgets()).action == "launch_launcher"

def test_launcher_visible_without_start_button_waits_for_update():
    assert decide(obs(launcher_visible=True, updating=True), Budgets()).action == "wait_update"

def test_launcher_ready_clicks_start():
    assert decide(obs(launcher_visible=True, start_button=True), Budgets()).action == "click_start"

def test_login_form_fills_credentials():
    assert decide(obs(login_form=True), Budgets()).action == "fill_form"

def test_character_select_picks_character():
    assert decide(obs(char_select=True), Budgets()).action == "pick_character"

def test_queue_over_budget_asks_human():
    d = decide(obs(queue_elapsed_s=121.0), Budgets(queue_s=120.0))
    assert d.action == "queue_wait"
```

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_decide.py -v`
Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现**

判定顺序固定：`hud` → `error` → `launcher_visible`（无则 launch）/`start_button`（无则 wait_update）/`click_start` → `login_form` → `char_select` → 其余按 `queue_elapsed_s` 给 `queue_wait`（超预算）或 `enter_game`。

- [ ] **Step 4: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_decide.py -v`
Expected: 8 passed

```bash
git add jx3auto/features/login/ tests/test_login_decide.py
git commit -m "feat(login): pure stage decision function"
```

---

### Task 5: 启动器阶段

**Files:**
- Create: `jx3auto/features/login/launcher.py`
- Modify: `jx3auto/core/window.py`（加 `show_window`）
- Test: `tests/test_login_launcher.py`

**Interfaces:**
- Consumes: `core.window.find_window / info_for_hwnd / physical_client_rect`、`core.session.GameSession`
- Produces:
  - `core.window.show_window(hwnd: int) -> bool` —— 仅当不可见/最小化时 `ShowWindow(SW_SHOW)`（或最小化时 `SW_RESTORE`）
  - `launcher.ensure_launcher(config: dict) -> WindowInfo` —— 找标题含 `login.launcher_title` 的窗口；隐藏则 `show_window`；没有就 `subprocess.Popen(login.launcher_exe)` 后轮询到出现（超时 `login.timeouts.launcher_s`）
  - `launcher.launcher_state(frame: np.ndarray, tpls: dict, threshold: float) -> str` —— `"ready" | "updating" | "unknown"`

- [ ] **Step 1: 写失败的测试** `tests/test_login_launcher.py`

```python
from jx3auto.features.login import launcher

def test_state_ready_when_start_button_matches(monkeypatch):
    monkeypatch.setattr(launcher, "best_match", lambda frame, tpl, thr: object())
    assert launcher.launcher_state(None, {"start_button": "S", "updating": "U"}, 0.85) == "ready"

def test_state_updating_when_only_updating_matches(monkeypatch):
    monkeypatch.setattr(launcher, "best_match",
                        lambda frame, tpl, thr: object() if tpl == "U" else None)
    assert launcher.launcher_state(None, {"start_button": "S", "updating": "U"}, 0.85) == "updating"

def test_state_unknown_when_nothing_matches(monkeypatch):
    monkeypatch.setattr(launcher, "best_match", lambda frame, tpl, thr: None)
    assert launcher.launcher_state(None, {"start_button": "S", "updating": "U"}, 0.85) == "unknown"

def test_show_window_shows_hidden_launcher(monkeypatch):
    calls = []
    monkeypatch.setattr(launcher.win32gui, "IsWindowVisible", lambda hwnd: False)
    monkeypatch.setattr(launcher.win32gui, "IsIconic", lambda hwnd: False)
    monkeypatch.setattr(launcher.win32gui, "ShowWindow", lambda hwnd, cmd: calls.append(cmd))
    launcher.show_window(0x1234)
    assert calls == [launcher.SW_SHOW]
```

（`show_window` 从 `core.window` 导入进 `launcher` 命名空间，测试才拦得住。）

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_launcher.py -v`
Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现**

`show_window`：`IsWindowVisible` 为假→`SW_SHOW`；`IsIconic` 为真→`SW_RESTORE`；否则不动，返回是否可见。`ensure_launcher`：`find_window(title_contains=[title], min_client=(800,600))`；找不到就 `subprocess.Popen([exe])` 并每 0.5s 重试到超时，抛 `RuntimeError("启动器没有出现")`。`launcher_state` 先看 `start_button` 再看 `updating`（顺序即优先级）。

- [ ] **Step 4: 真机裁模板并冒烟**

Run: `.\.venv\Scripts\python.exe -m jx3auto capture --out debug\launcher.png --title 剑网3系列启动器`
裁「开始游戏」按钮 → `templates/login/start_button.png`；若有更新态文案，另裁 `templates/login/updating.png`。

- [ ] **Step 5: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_launcher.py -v`
Expected: 3 passed

```bash
git add jx3auto/features/login/launcher.py jx3auto/core/window.py tests/test_login_launcher.py templates/login/
git commit -m "feat(login): launcher stage (restore from tray, start or detect update)"
```

---

### Task 6: 登录表单阶段

**Files:**
- Create: `jx3auto/features/login/loginform.py`
- Test: `tests/test_login_form.py`

**Interfaces:**
- Consumes: `core.input.post_text / post_backspace`、`core.vision.count_dots / best_match`
- Produces:
  - `fill_password(session: GameSession, frame: np.ndarray, cfg: dict) -> bool` —— 点密码框 → `post_backspace` 清空 → `post_text` 投密码 → `count_dots` 校验长度相等
  - `submit(session: GameSession, cfg: dict) -> None` —— 点「登录」（模板优先，`login.login_button` 坐标兜底）
  - `password_ok(frame: np.ndarray, cfg: dict, want: int) -> bool` —— 纯判定，便于单测

- [ ] **Step 1: 写失败的测试** `tests/test_login_form.py`

```python
import numpy as np
import jx3auto.features.login.loginform as lf

def test_password_ok_true_when_dot_count_matches(monkeypatch):
    monkeypatch.setattr(lf, "count_dots", lambda frame, box: 8)
    assert lf.password_ok(np.zeros((10, 10, 3), np.uint8), {"password_field": [1, 2, 3, 4]}, 8) is True

def test_password_ok_false_when_count_differs(monkeypatch):
    monkeypatch.setattr(lf, "count_dots", lambda frame, box: 7)
    assert lf.password_ok(np.zeros((10, 10, 3), np.uint8), {"password_field": [1, 2, 3, 4]}, 8) is False

def test_fill_clears_before_typing(monkeypatch):
    order = []
    monkeypatch.setattr(lf, "post_backspace", lambda hwnd, count, delay_ms=40: order.append("clear"))
    monkeypatch.setattr(lf, "post_text", lambda hwnd, text, delay_ms=60: order.append("type"))
    monkeypatch.setattr(lf, "password_ok", lambda frame, cfg, want: True)
    session = _FakeSession()
    lf.fill_password(session, None, {"password_field": [1, 2, 3, 4], "password": "pw"})
    assert order == ["clear", "type"]
```

（`_FakeSession` 是测试文件里 5 行假类：`click_client(*args)` 记账、`grab()` 返回 `np.zeros((10,10,3), np.uint8)`、`info` 带 `hwnd=1`。）

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_form.py -v`
Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现**

`fill_password`：`session.click_client(*cfg["password_field"])` → `post_backspace(hwnd, 40)`（多退无害）→ `post_text(hwnd, password)` → `session.grab()` → `password_ok`。`password_field` 是密码框在客户区的矩形 `[x, y, w, h]`（不是单点；点击取矩形中心）。

- [ ] **Step 4: 真机验证（需登出到登录页）**

Run: `.\.venv\Scripts\python.exe -m jx3auto login --stop-after form --dry-run`（`--dry-run` 只填不点登录）
Expected: 日志 `password_ok: 8/8`，截图里密码框圆点数与配置一致

- [ ] **Step 5: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_form.py -v`
Expected: 2 passed

```bash
git add jx3auto/features/login/loginform.py tests/test_login_form.py templates/login/
git commit -m "feat(login): fill password via WM_CHAR and verify dot count"
```

---

### Task 7: 选角阶段

**Files:**
- Create: `jx3auto/features/login/charselect.py`
- Test: `tests/test_login_charselect.py`

**Interfaces:**
- Produces:
  - `character_template(cfg: dict, name: str) -> str` —— 由角色名算模板名 `login/characters/<name>`，名字里的 `/ \ : * ? " < > |` 替换为 `_`（纯函数）
  - `pick_character(session: GameSession, frame: np.ndarray, cfg: dict) -> bool` —— 右侧面板内匹配角色行模板，命中则点行，未命中返回 False（调用方报错退出）
  - `enter_game(session: GameSession, cfg: dict) -> None` —— 点底部「进入游戏」（模板优先，坐标兜底）

- [ ] **Step 1: 写失败的测试** `tests/test_login_charselect.py`

```python
from jx3auto.features.login.charselect import character_template

def test_template_name_uses_character_name():
    assert character_template({"character": "示例角色"}, "示例角色") == "login/characters/示例角色"

def test_template_name_sanitizes_illegal_chars():
    assert character_template({}, 'a/b:c*d') == "login/characters/a_b_c_d"
```

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_charselect.py -v`
Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现**

`pick_character` 用 `core.vision.best_match` 在整帧里找角色行模板（行位置随列表变化，不写死坐标），命中后 `session.click_match`。`enter_game` 用模板 `login/enter_game`，未命中则回退 `cfg["login"]["enter_game_click"]`。

- [ ] **Step 4: 真机裁模板并验证**

Run: `.\.venv\Scripts\python.exe -m jx3auto login --stop-after select --dry-run`
裁：角色行 `templates/login/characters/示例角色.png`、`templates/login/enter_game.png`
Expected: 日志 `picked 示例角色 at (cx,cy)`，截图有标注框

- [ ] **Step 5: 运行确认通过并提交**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_charselect.py -v`
Expected: 2 passed

```bash
git add jx3auto/features/login/charselect.py tests/test_login_charselect.py templates/login/
git commit -m "feat(login): pick character by name and enter game"
```

---

### Task 8: 编排 + CLI + 结果状态

**Files:**
- Create: `jx3auto/features/login/task.py`、`jx3auto/features/login/command.py`
- Modify: `jx3auto/cli.py`（注册子命令）、`config.yaml`（`login` 段）、`.gitignore`（加 `config.local.yaml`）
- Test: `tests/test_login_task.py`

**Interfaces:**
- Consumes: Task 1–7 的全部产出
- Produces:
  - `run(config: dict, dry_run: bool | None = None, stop_after: str | None = None, resume: bool = False, log: Callable[[str], None] = print) -> TaskResult`
  - `TaskResult.message` 前缀约定：`"登录完成"` / `"已经在游戏里"` / `"游戏在更新"` / `"排队中"` / `"已停止：<原因>"`
  - 子命令 `login`，参数 `--dry-run`、`--stop-after {launcher,form,select}`、`--resume`
  - `config.yaml` 的 `login` 段（账号/密码留空、`character: 示例角色`、`launcher_exe`、模板名、超时；`password_field` 与坐标兜底）

- [ ] **Step 1: 写失败的测试** `tests/test_login_task.py`

```python
import jx3auto.features.login.task as task
from jx3auto.core.run import TaskResult

def test_queue_wait_message_prefix(monkeypatch):
    monkeypatch.setattr(task, "LoginLoop", _FakeLoop(queue_wait=True))
    res = task.run({"login": {"account": "a", "password": "p", "character": "示例角色"}}, dry_run=True)
    assert isinstance(res, TaskResult) and res.message.startswith("排队中")

def test_already_in_game_message(monkeypatch):
    monkeypatch.setattr(task, "LoginLoop", _FakeLoop(done=True))
    res = task.run({"login": {"account": "a", "password": "p"}}, dry_run=True)
    assert res.ok and res.message == "已经在游戏里"

def test_client_size_mismatch_is_reported():
    assert task.client_size_ok((1920, 1080), (2560, 1351)) is False
    assert task.client_size_ok((2560, 1351), (2560, 1351)) is True

def test_observation_picks_up_error_text(monkeypatch):
    monkeypatch.setattr(task, "match_error", lambda frame, cfg: "maintenance")
    assert task.observe_errors(None, {"login": {}}) == "maintenance"
```

（`_FakeLoop` 是本测试文件里 20 行的假实现：`__init__(self, **flags)`、`step() -> Decision`、`close()`。）

- [ ] **Step 2: 运行确认失败**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_task.py -v`
Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现编排**

`LoginLoop` 持 `GameSession` 与各阶段函数；循环：取一帧 → 用 Task 5–7 的探测函数构造 `Observation` → `decide()` → 执行 `action` → 落截图。`action == "queue_wait"` 直接返回 `queue_wait` 结果；`stop` 返回 `已停止：<reason>`；`done` 返回 `已经在游戏里`（若本次点过「登录」则 `登录完成`）。`--stop-after` 到达指定阶段就收工；`--resume` 只跑「等 HUD」循环，不做任何点击。

同时实现两个小函数：
- `client_size_ok(size: tuple[int,int], expected: tuple[int,int]) -> bool` —— 启动前 assert 客户区，不符直接返回失败结果并留图
- `observe_errors(frame, cfg) -> str | None` —— 依次匹配 `error_already_online` / `error_disconnected` / `error_maintenance` 三个模板，命中即返回对应 key（异常文案裁模板时一并采集；采集不到就先留空，`match_error` 默认返回 `None`）

- [ ] **Step 4: 写 config 段与 .gitignore**

`config.yaml` 增 `login:`（见 Interfaces）；`.gitignore` 增 `config.local.yaml`；`config.local.yaml.example` 写 `login: {account: "手机号", password: "密码", character: "示例角色"}`。

- [ ] **Step 5: 运行测试 + 全量编译**

Run: `.\.venv\Scripts\python.exe -m pytest -q`
Expected: 全部通过

Run: `.\.venv\Scripts\python.exe -m jx3auto login --help`
Expected: 显示 `--dry-run / --stop-after / --resume`

- [ ] **Step 6: 提交**

```bash
git add jx3auto/features/login/task.py jx3auto/features/login/command.py jx3auto/cli.py config.yaml config.local.yaml.example .gitignore tests/test_login_task.py
git commit -m "feat(login): orchestration, CLI and result statuses"
```

---

### Task 9: HUD 锚点与排队判定落地

**Files:**
- Modify: `jx3auto/features/login/task.py`（接 HUD 与 queue 计时）
- Test: `tests/test_login_queue.py`

**Interfaces:**
- Produces: `hud_visible(frame, cfg, threshold) -> bool`（模板 `login/hud_lantern`）；`queue_elapsed(now_ts: float, clicked_at: float) -> float`（纯函数，秒）

- [ ] **Step 1: 写失败的测试** `tests/test_login_queue.py`

```python
from jx3auto.features.login.task import queue_elapsed

def test_queue_elapsed_seconds():
    assert queue_elapsed(1000.0, 880.0) == 120.0

def test_queue_elapsed_never_negative():
    assert queue_elapsed(100.0, 200.0) == 0.0
```

- [ ] **Step 2: 运行确认失败 → 实现 → 确认通过**

Run: `.\.venv\Scripts\python.exe -m pytest tests/test_login_queue.py -v`
Expected: 先 FAIL，实现后 2 passed

- [ ] **Step 3: 裁 HUD 模板并验证**

从世界画面裁右上角花萼楼灯笼 → `templates/login/hud_lantern.png`（约 (2250,62) 附近 60×40）。
Run: `.\.venv\Scripts\python.exe -m jx3auto login --resume`
Expected: 世界画面下 3 秒内报「已经在游戏里」

- [ ] **Step 4: 提交**

```bash
git add jx3auto/features/login/task.py templates/login/hud_lantern.png tests/test_login_queue.py
git commit -m "feat(login): HUD anchor and queue timing"
```

---

### Task 10: 计划任务 + 插件工具 + 文档

**Files:**
- Create: `run_login.cmd`
- Modify: `tools/setup_tasks.ps1`（加 `JX3-Login`）、`dsh-plugin/lib/index.js`（加 `jx3_login` 工具）、`README.md`
- Test: 手工（无单测）

**Interfaces:**
- Produces: 计划任务 `JX3-Login` 执行 `run_login.cmd`；插件工具 `jx3_login`（无参数，触发任务并读 `debug/runs/*_login/result.json`，等待上限 300 秒）

- [ ] **Step 1: 写 `run_login.cmd`**（照 `run_chabing.cmd`，日志 `debug\scheduled_login.log`）

- [ ] **Step 2: `tools/setup_tasks.ps1` 加一条** `@{ Name = "JX3-Login"; Script = "run_login.cmd" }`

- [ ] **Step 3: 插件加工具**（复制 `jx3_chabing_daily` 的写法，`suffix` 用 `_login`，等待 300s）

- [ ] **Step 4: 用户在管理员终端重跑 `setup_tasks.ps1`，再真机跑一次全链路**

Run: `schtasks /run /tn "JX3-Login"`（游戏先退到登录页）
Expected: `debug/runs/*_login/result.json` 里 `message` 以「登录完成」开头

- [ ] **Step 5: README 补一节**「登录（login）」：流程、配置、模板清单、失败分支

- [ ] **Step 6: 提交**

```bash
git add run_login.cmd tools/setup_tasks.ps1 dsh-plugin/lib/index.js README.md
git commit -m "feat(login): scheduled task, plugin tool and docs"
```

---

## 执行顺序与依赖

1 → 2 → 3 → 4（纯函数层，可并行）→ 5、6、7（三个阶段，各自独立）→ 8（编排）→ 9（HUD/排队）→ 10（接线）。

每个阶段任务都需要在真机上裁模板；裁之前先跑对应的 `--stop-after <阶段>` 让它把那一屏截下来，再裁。

## 真机验证成本提醒

每次验证冷启动都要**先退出游戏**（回到登录页），一轮约 3 分钟。建议一次把 5–7 的模板裁完再跑第 8 步的整链测试，别来回重登。
