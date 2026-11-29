#!/usr/bin/env python
"""提交前体检：这个仓库里有没有「该忽略的没忽略、该入库的没入库、密钥漏了」。

用法：
    python tools/check_repo.py            # 报告（发现问题返回 1）
    python tools/check_repo.py --strict   # 任何警告都算失败（可挂 pre-commit）
    python tools/check_repo.py --max-mb 10

它做五件事：
  1. 大文件：已跟踪文件里超过阈值的（GitHub 单文件 100MB 硬限，50MB 会警告）
  2. 密钥：已跟踪的文本文件里像密码/令牌的赋值（空值和占位符不算）
  3. 不该入库却被跟踪：.venv / debug / data/flights / config.local.yaml 这类
  4. 该入库却没入库：运行必需的配置与资源（例如 data/quest_targets.json）
  5. 工作区状态：未提交的改动、未跟踪的新文件

为什么要有它：2026-11-29 第一次推 GitHub 时发现 data/quest_targets.json
被 .gitignore 的 data/ 顺手排除了——功能代码在库里，运行必需的目标点表却不在，
别人 clone 下来 goto_point 直接找不到目标。
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# 这些路径**永远**不该进版本库
NEVER_TRACK = (
    ".venv/",
    "__pycache__/",
    "debug/",
    "data/flights/",
    "config.local.yaml",
    ".superpowers/",
)
# 后缀永远不该进库（产物类）
NEVER_TRACK_SUFFIX = (".pyc", ".log", ".pt.tmp")

# 运行必需、必须在库里（缺了别人 clone 下来就跑不起来）
REQUIRED = (
    "README.md",
    "requirements.txt",
    "config.yaml",
    "data/quest_targets.json",
    "models/compass.json",
)

# 长得像密钥的赋值；值太短、空串、占位符都不算
SECRET_RE = re.compile(
    r"""(?ix)
    \b(password|passwd|pwd|token|secret|api[_-]?key|access[_-]?key|private[_-]?key)
    \b\s*[:=]\s*
    (?P<quote>["'])(?P<value>[^"']{0,200})(?P=quote)
    """
)
PLACEHOLDERS = {
    "", "你的密码", "your-password", "changeme", "xxx", "***", "todo", "none", "null",
    "password", "secret", "token", "填这里", "<your-token>",
}

TEXT_SUFFIX = (
    ".py", ".md", ".yaml", ".yml", ".json", ".txt", ".ps1", ".bat", ".cmd",
    ".cfg", ".ini", ".toml", ".js", ".ts", ".html", ".css", ".sh",
)


def run_git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="ignore"
    )
    return result.stdout


def tracked_files() -> list[str]:
    out = run_git("ls-files", "-z")
    return [name for name in out.split("\0") if name]


def check_large(files: list[str], max_mb: float) -> list[str]:
    """已跟踪文件里超过阈值的。"""
    limit = max_mb * 1024 * 1024
    problems = []
    for name in files:
        path = ROOT / name
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size > limit:
            problems.append(f"{name}  {size / 1024 / 1024:.1f}MB（阈值 {max_mb:.0f}MB）")
    return problems


def looks_like_secret(value: str) -> bool:
    """判断一个赋值右值是不是真的密钥（空的、占位的都不算）。"""
    text = value.strip()
    if text.lower() in PLACEHOLDERS:
        return False
    if len(text) < 6:
        return False
    # 全是占位符风格（如 你的密码/xxxx/***）也放过
    if set(text) <= set("*xX-_. "):
        return False
    return True


def check_secrets(files: list[str]) -> list[str]:
    """已跟踪文本文件里像真密钥的赋值。"""
    problems = []
    for name in files:
        if not name.lower().endswith(TEXT_SUFFIX):
            continue
        path = ROOT / name
        try:
            if path.stat().st_size > 512 * 1024:      # 超大文件不扫
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for match in SECRET_RE.finditer(line):
                if looks_like_secret(match.group("value")):
                    problems.append(f"{name}:{lineno}  {match.group(1)} = {'*' * 6}")
    return problems


def check_never_track(files: list[str]) -> list[str]:
    """不该入库却被跟踪的文件。"""
    problems = []
    for name in files:
        # 模板文件（xxx.example）是要进库的，不算「不该入库」
        if name.endswith(".example"):
            continue
        if name.startswith(NEVER_TRACK) or name.endswith(NEVER_TRACK_SUFFIX):
            problems.append(name)
    return problems


def check_required(files: list[str]) -> list[str]:
    """运行必需但不在库里的文件。"""
    have = set(files)
    return [name for name in REQUIRED if name not in have and (ROOT / name).exists()]


def check_missing_on_disk(files: list[str]) -> list[str]:
    """在库里但工作区已经没有的文件（通常是删了没提交）。"""
    return [name for name in files if not (ROOT / name).exists()]


def check_worktree() -> list[str]:
    """未提交的改动 / 未跟踪的新文件。"""
    status = run_git("status", "--porcelain").strip()
    if not status:
        return []
    lines = []
    for row in status.splitlines()[:20]:
        lines.append(row)
    if len(status.splitlines()) > 20:
        lines.append(f"… 还有 {len(status.splitlines()) - 20} 行")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="提交前体检：大文件 / 密钥 / 忽略规则")
    parser.add_argument("--max-mb", type=float, default=5.0, help="单个文件超过多少 MB 报告（默认 5）")
    parser.add_argument("--strict", action="store_true", help="有警告也返回非零（可挂 pre-commit）")
    args = parser.parse_args(argv)

    files = tracked_files()
    if not files:
        print("这不是一个 git 仓库（或还没有任何提交）")
        return 2

    sections: list[tuple[str, list[str], str]] = [
        ("不该入库却被跟踪", check_never_track(files), "从库里 remove 并加进 .gitignore"),
        ("运行必需却没入库", check_required(files), "用 git add -f 或改 .gitignore 例外"),
        ("疑似密钥", check_secrets(files), "移到 config.local.yaml 并把模板留占位符"),
        ("大文件", check_large(files, args.max_mb), "从库里移除，改用外部存放/发布产物"),
        ("库里记录但磁盘上没有", check_missing_on_disk(files), "git rm 或把文件找回来"),
        ("工作区未提交的改动", check_worktree(), "确认是否要提交"),
    ]

    print(f"仓库：{ROOT}")
    print(f"已跟踪 {len(files)} 个文件\n")

    failed = 0
    warned = 0
    for title, problems, fix in sections:
        if not problems:
            print(f"  ✅ {title}")
            continue
        # 「密钥」和「不该入库」算失败，其余算警告
        severe = title in ("疑似密钥", "不该入库却被跟踪", "运行必需却没入库")
        if severe:
            failed += 1
            mark = "❌"
        else:
            warned += 1
            mark = "⚠️ "
        print(f"  {mark} {title}（{len(problems)}）")
        for row in problems[:10]:
            print(f"       {row}")
        if len(problems) > 10:
            print(f"       … 还有 {len(problems) - 10} 条")
        print(f"       处理建议：{fix}")

    print()
    if failed:
        print(f"结论：{failed} 项需要处理" + (f"，{warned} 项警告" if warned else ""))
        return 1
    if warned:
        print(f"结论：可用，但有 {warned} 项警告")
        return 1 if args.strict else 0
    print("结论：干净，可以提交")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
