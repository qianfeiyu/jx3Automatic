"""运行通用件：结果对象、运行目录、模板查找、轮询、截图收集。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from .capture import save_image
from .elevated import is_admin
from .session import GameSession
from .vision import Match, best_match


@dataclass
class TaskResult:
    ok: bool
    message: str
    run_dir: Path
    screenshots: list[Path] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "message": self.message,
            "run_dir": str(self.run_dir),
            "screenshots": [str(path) for path in self.screenshots],
        }

    def write(self) -> Path:
        """把结果落盘到 run_dir/result.json（插件靠它读结果）。"""
        path = self.run_dir / "result.json"
        path.write_text(json.dumps(self.as_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return path


class Shots:
    """按名称保存运行截图，并记下路径供结果返回。"""

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = Path(run_dir)
        self.paths: list[Path] = []

    def save(self, name: str, image: np.ndarray) -> Path:
        path = save_image(self.run_dir / name, image)
        self.paths.append(path)
        return path


def project_root() -> Path:
    """仓库根目录（jx3auto 包的上一级）。"""
    return Path(__file__).resolve().parents[2]


def resolve_template(root: Path, name: str | None) -> Path | None:
    """模板名 → 文件路径；相对名会依次在 cwd、root、root/templates 下找。"""
    if name is None or str(name).strip() == "":
        return None
    raw = Path(str(name))
    candidates: list[Path] = []
    if raw.is_absolute():
        candidates.append(raw)
    else:
        candidates.append(Path.cwd() / raw)
        candidates.append(root / raw)
        candidates.append(root / "templates" / raw)
    if raw.suffix == "":
        candidates.extend(path.with_suffix(".png") for path in list(candidates))
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"template {name!r} not found; tried:\n" + "\n".join(f"  - {path}" for path in candidates)
    )


def new_run_dir(root: Path, label: str = "run") -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = root / "debug" / "runs" / f"{stamp}_{label}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def elevation_error() -> str | None:
    """非管理员时返回提示文案（游戏会丢弃普通进程的合成点击）。"""
    if is_admin():
        return None
    return "需要管理员权限：请在「终端(管理员)」里运行，否则游戏会忽略合成点击"


def wait_for_template(
    session: GameSession,
    template: np.ndarray,
    timeout_s: float,
    threshold: float = 0.85,
    present: bool = True,
    interval_s: float = 0.25,
) -> tuple[Match | None, np.ndarray | None]:
    """轮询直到模板出现（present=True）或消失。"""
    deadline = time.time() + max(0.1, timeout_s)
    last_frame: np.ndarray | None = None
    while True:
        frame = session.grab()
        last_frame = frame
        match = best_match(frame, template, threshold=threshold)
        if (match is not None) == present:
            return match, frame
        if time.time() >= deadline:
            return None, last_frame
        time.sleep(interval_s)
