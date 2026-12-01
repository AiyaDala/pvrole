"""实验8集成层配置加载。

与 `config/ai_config.json` 分开：AI 配置决定“模型怎么答”，集成配置决定
“任务怎么流转、数据留多久、演示开关是否可用”。这样调整任务并发或保留期
不会改变已评测过的模型/Prompt 版本。
"""

from __future__ import annotations

import json
from pathlib import Path

INTEGRATION_CONFIG_REL = "config/integration.json"

DEFAULTS = {
    "version": "1.0.0",
    "task": {
        "max_active_per_client": 2,
        "max_active_global": 8,
        "dedupe_window_seconds": 5,
        "poll_interval_ms": 700,
        "slow_warning_seconds": 15,
        "retention_days": 7,
    },
    "saved_results": {
        "retention_days": 30,
        "max_items": 3,
    },
    "demo": {
        "allow_simulation": False,
        "allowed_simulations": ["timeout", "unavailable", "invalid_output", "slow", "refusal"],
    },
}


def _merge(defaults: dict, raw: dict) -> dict:
    merged = {}
    for key, value in defaults.items():
        if isinstance(value, dict):
            child = raw.get(key) if isinstance(raw, dict) else None
            merged[key] = _merge(value, child if isinstance(child, dict) else {})
        else:
            merged[key] = raw.get(key, value) if isinstance(raw, dict) else value
    if isinstance(raw, dict):
        for key, value in raw.items():
            merged.setdefault(key, value)
    return merged


def load_integration_config(project_root: Path, path: Path | None = None) -> dict:
    """读取集成配置；文件缺失时回退到安全默认值（模拟关闭）。"""
    config_path = path if path is not None else (Path(project_root) / INTEGRATION_CONFIG_REL)
    raw: dict = {}
    if config_path.exists():
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    config = _merge(DEFAULTS, raw if isinstance(raw, dict) else {})

    task = config["task"]
    task["max_active_per_client"] = max(1, int(task.get("max_active_per_client", 2)))
    task["max_active_global"] = max(task["max_active_per_client"], int(task.get("max_active_global", 8)))
    task["dedupe_window_seconds"] = max(0, int(task.get("dedupe_window_seconds", 5)))
    task["poll_interval_ms"] = min(max(200, int(task.get("poll_interval_ms", 700))), 5000)
    task["slow_warning_seconds"] = max(1, int(task.get("slow_warning_seconds", 15)))
    task["retention_days"] = max(0, int(task.get("retention_days", 7)))

    saved = config["saved_results"]
    saved["retention_days"] = max(0, int(saved.get("retention_days", 30)))
    saved["max_items"] = max(1, min(3, int(saved.get("max_items", 3))))

    demo = config["demo"]
    demo["allow_simulation"] = bool(demo.get("allow_simulation", False))
    allowed = demo.get("allowed_simulations") or DEFAULTS["demo"]["allowed_simulations"]
    demo["allowed_simulations"] = [str(item).strip() for item in allowed if str(item).strip()]

    config["_config_path"] = str(config_path)
    return config