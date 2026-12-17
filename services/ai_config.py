"""核心AI能力配置加载与校验。

把模型名称、Prompt、检索与输出校验等影响结果的参数集中到 config/ai_config.json，
密钥（MODEL_API_KEY）与不稳定的服务地址（MODEL_BASE_URL）仍通过环境变量注入，
不写入代码或仓库。这样替换模型或比较不同版本时只改配置或环境变量。
"""

from __future__ import annotations

import json
import os
from pathlib import Path


DEFAULT_CONFIG_REL = "config/ai_config.json"


def load_config(project_root: Path, path: Path | None = None) -> dict:
    """读取并校验实验7核心AI配置。

    - path 为空时读取默认 config/ai_config.json；
    - 校验必要字段并给输出字段补默认值；
    - 从环境变量 MODEL_API_KEY、MODEL_BASE_URL、AI_PROVIDER 注入密钥与服务信息。
    """
    config_path = path if path is not None else (Path(project_root) / DEFAULT_CONFIG_REL)
    raw = json.loads(config_path.read_text(encoding="utf-8"))

    model = raw.setdefault("model", {})
    retrieval = raw.setdefault("retrieval", {})
    output = raw.setdefault("output", {})
    limits = raw.setdefault("limits", {})

    model.setdefault("provider", "cloud")
    model.setdefault("name", "deepseek-flash")
    model.setdefault("base_url", "https://api.deepseek.com/v1")
    model.setdefault("temperature", 0.2)
    model.setdefault("timeout_seconds", 30)
    model.setdefault("max_tokens", 800)
    model.setdefault("max_retries", 1)
    model.setdefault("strict_json", True)

    retrieval.setdefault("enabled", True)
    retrieval.setdefault("top_k", 3)
    retrieval.setdefault("chunk_size", 800)
    retrieval.setdefault("overlap", 120)
    retrieval.setdefault("min_keyword_score", 1)

    output.setdefault("max_behaviors", 3)
    output.setdefault("confidence_values", ["高", "中", "低"])

    limits.setdefault("scene_max_chars", 1000)
    limits.setdefault("choices_max_chars", 500)
    limits.setdefault("secondary_goals_max_chars", 200)
    limits.setdefault("name_max_chars", 50)
    limits.setdefault("identity_max_chars", 100)
    limits.setdefault("goals_max_chars", 200)
    limits.setdefault("personality_max_chars", 200)
    limits.setdefault("capabilities_max_chars", 300)
    limits.setdefault("relationships_max_chars", 200)
    limits.setdefault("boundaries_max_chars", 200)
    limits.setdefault("background_max_chars", 300)

    world = raw.setdefault("world", {})
    world.setdefault("always_on_max_count", 5)
    world.setdefault("always_on_max_chars", 1500)
    world.setdefault("retrieval_top_k", 3)

    # 密钥和服务地址从环境变量读取，绝不进入配置或日志。
    model["provider"] = os.getenv("AI_PROVIDER", model.get("provider", "cloud")).lower()
    model["api_key"] = os.getenv("MODEL_API_KEY", "").strip()
    model["base_url"] = os.getenv("MODEL_BASE_URL", model.get("base_url", "")).rstrip("/")
    model["name"] = os.getenv("MODEL_NAME", model.get("name", "deepseek-flash")).strip()

    raw["_config_path"] = str(config_path)
    return raw


def effective_provider(config: dict) -> str:
    return str(config["model"].get("provider", "cloud")).lower()
