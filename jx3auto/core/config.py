"""config.yaml 读取，叠加可选的本地私密配置。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

LOCAL_CONFIG_NAME = "config.local.yaml"


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """返回新 dict：override 覆盖 base；dict 递归合并，其余直接替换。"""
    merged: dict[str, Any] = dict(base)
    for key, value in override.items():
        current = merged.get(key)
        if isinstance(current, dict) and isinstance(value, dict):
            merged[key] = deep_merge(current, value)
        else:
            merged[key] = value
    return merged


def load_config(
    path: str | Path,
    local_path: str | Path | None = None,
) -> dict[str, Any]:
    """读主配置；存在本地配置（默认主配置同目录的 config.local.yaml）时覆盖合并。"""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"config not found: {target}")
    with target.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ValueError("config.yaml must be a mapping")

    local = Path(local_path) if local_path else target.with_name(LOCAL_CONFIG_NAME)
    if local.is_file():
        with local.open("r", encoding="utf-8") as handle:
            extra = yaml.safe_load(handle) or {}
        if isinstance(extra, dict) and extra:
            data = deep_merge(data, extra)
    return data
