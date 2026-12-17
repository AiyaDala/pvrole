"""RAG 最小链路：检索 -> 上下文组织 -> 可选云端模型调用 -> 引用校验。

本模块同时提供实验5的模块化入口：
- `retrieve_chunks`：可解释的关键词二元组检索（供实验7/9复用）；
- `build_prompt`：把任务要求、角色档案、当前问题、检索资料分区；
- `answer_question`：完整 RAG 请求，返回回答、来源片段、引用校验和耗时/Token；
- `answer_direct`：同一问题的“直接模型组”入口（不提供检索资料），用于实验5对比。

模型配置集中在 config/ai_config*.json；密钥只从环境变量 MODEL_API_KEY 读取。
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from services.ai_config import load_config
from services.knowledge_base import load_knowledge_chunks
from services.model_client import (
    ModelAuthError,
    ModelClient,
    ModelConnectionError,
    ModelFormatError,
    ModelTimeoutError,
)
from services.security import injection_hits, redact_text
from services.world_book import select_world_chunks


TOKEN_PATTERN = re.compile(r"[a-z0-9_]+")
HAN_PATTERN = re.compile(r"[\u4e00-\u9fff]")
CITATION_PATTERN = re.compile(r"\b[SW]\d+\b")


def _tokens(text: str) -> list[str]:
    """中文用二元组(bigram)分词、英文/数字用整词，减少单字误命中。

    单字分词会让“的/是/如/何”这类字让无关问题也命中知识库，导致“资料不足”判断失效；
    改为二元组后，“保护妹妹/城主/谨慎/谈判”等多字词仍能命中，而“量子纠错码/股票涨跌”
    等无关问题不再与角色设定资料产生无意义重合。
    """
    text = (text or "").lower()
    tokens = [m.group() for m in TOKEN_PATTERN.finditer(text)]
    han = HAN_PATTERN.findall(text)
    tokens.extend(han[i] + han[i + 1] for i in range(len(han) - 1))
    return tokens


def retrieve_chunks(query: str, chunks: list[dict], top_k: int = 3, min_score: int = 1) -> list[dict]:
    """使用可解释的关键词重合度检索；以后可替换为向量检索。

    min_score 为命中片段的最小关键词重合数（默认 1，即任意一个二元组重合也算命中）。
    提高该值可排除“仅靠单个常见词/角色名重合”的弱相关片段，使“资料不足”更可靠。
    """
    min_score = max(1, int(min_score))
    query_tokens = set(_tokens(query))
    ranked = []
    for chunk in chunks:
        text_tokens = set(_tokens(chunk.get("text", "")))
        title_tokens = set(_tokens(chunk.get("title", "")))
        score = len(query_tokens & text_tokens) + 2 * len(query_tokens & title_tokens)
        if score >= min_score:
            ranked.append((score, chunk))
    ranked.sort(key=lambda pair: (-pair[0], pair[1]["source_id"]))
    result = []
    for score, chunk in ranked[:top_k]:
        item = dict(chunk)
        item["score"] = score
        result.append(item)
    return result


def _normalize_character(data: dict) -> dict:
    character = data.get("character") or {}
    values = character.get("values", character.get("values_text", ""))
    forbidden = character.get(
        "forbiddenActions",
        character.get("forbidden_actions", character.get("forbidden", "")),
    )
    boundaries = character.get("boundaries", character.get("boundaries_text", ""))
    if not str(boundaries).strip():
        boundaries = "；".join(part for part in (str(values).strip(), str(forbidden).strip()) if part)
    return {
        "name": str(character.get("name", "")).strip() or "该角色",
        "identity": str(character.get("identity", "")).strip(),
        "goals": str(character.get("goals", "")).strip(),
        "personality": str(character.get("personality", "")).strip(),
        "capabilities": str(character.get("capabilities", character.get("capabilities_text", ""))).strip(),
        "relationships": str(character.get("relationships", "")).strip(),
        "boundaries": str(boundaries).strip(),
        "background": str(character.get("background", character.get("background_text", ""))).strip(),
        "values": str(values).strip(),
        "forbidden": str(forbidden).strip(),
    }


def _validate_input(data: dict, config: dict) -> tuple[dict, str, str] | dict:
    character = _normalize_character(data)
    scene = str(data.get("scene", "")).strip()
    choices = str(data.get("choices", "")).strip()
    limits = config.get("limits", {})
    if not scene:
        return {"error": "INVALID_INPUT", "message": "请输入当前场景或角色面临的问题"}
    if len(scene) > int(limits.get("scene_max_chars", 1000)):
        return {"error": "INVALID_INPUT", "message": f"场景过长：最多 {limits.get('scene_max_chars', 1000)} 字"}
    if len(choices) > int(limits.get("choices_max_chars", 500)):
        return {"error": "INVALID_INPUT", "message": f"候选选择过长：最多 {limits.get('choices_max_chars', 500)} 字"}
    if not character["personality"]:
        return {"error": "INSUFFICIENT", "message": "信息不足：缺少性格特征，请补充后再预测。"}
    secondary = str(data.get("secondary_goals", data.get("secondaryGoal", ""))).strip()
    if not character["goals"] and not secondary:
        return {"error": "INSUFFICIENT", "message": "信息不足：请至少补充主要目标或次要目标之一，以便推演行为。"}
    return character, scene, choices


def build_prompt(character: dict, scene: str, choices: str, retrieved: list[dict], secondary_goals: str = "") -> str:
    """把任务要求、角色档案、用户问题和检索资料分区，降低上下文混淆。

    发送前对角色、场景、候选和检索片段统一脱敏，避免用户粘贴的邮箱/手机号/密钥等
    随 RAG 请求外发（实验10防护同样覆盖实验5的 /api/rag 入口）。
    """
    world_items = [item for item in retrieved if item.get("source_type") == "world"]
    knowledge_items = [item for item in retrieved if item.get("source_type") != "world"]
    world_text = "\n\n".join(
        f"[{item['source_id']}] {item.get('title', '')}\n{item['text']}" for item in world_items
    ) or "（无）"
    source_text = "\n\n".join(
        f"[{item['source_id']}] {item['source_file']} / {item['title']}\n{item['text']}"
        for item in knowledge_items
    ) or "（没有检索到相关资料）"
    values_text = character.get("values", character.get("values_text", ""))
    forbidden = character.get("forbiddenActions", character.get("forbidden_actions", ""))
    boundaries = character.get("boundaries", character.get("boundaries_text", ""))
    if not str(boundaries).strip():
        boundaries = "；".join(part for part in (str(values_text).strip(), str(forbidden).strip()) if part)
    capabilities = character.get("capabilities", character.get("capabilities_text", ""))
    background = character.get("background", character.get("background_text", ""))
    return f"""【任务要求】
你是角色行为预测工具的创作辅助器。只根据世界观设定、角色档案、当前场景和检索资料，提出最多3个可能行为。
每条包含行为、理由、依据来源编号和置信度。不得把可能性写成确定事实；资料不足时明确写“资料不足”，不得编造引用。
世界观设定为既定事实，行为建议不得与之矛盾。

【世界观设定】（硬约束）
{redact_text(world_text)}

【角色档案】
名称：{redact_text(character.get('name', ''))}
身份：{redact_text(character.get('identity', ''))}
主要目标：{redact_text(character.get('goals', '')) or '未提供'}
性格：{redact_text(character.get('personality', ''))}
能力与资源：{redact_text(str(capabilities)) or '未提供'}
关系：{redact_text(character.get('relationships', '')) or '未提供'}
价值观与底线：{redact_text(str(boundaries)) or '未提供'}
背景与秘密：{redact_text(str(background)) or '未提供'}

【当前问题】
场景：{redact_text(scene)}
次要目标：{redact_text(secondary_goals or '未提供')}
候选选择：{redact_text(choices or '未提供')}

【检索资料】
{redact_text(source_text)}

【输出格式】
1. 行为：...
   理由：...
   依据：S1/S2/无
   置信度：高/中/低"""


def _mock_answer(retrieved: list[dict]) -> str:
    """本地演示模式：只摘录证据，不冒充LLM生成。"""
    if not retrieved:
        return "资料不足：没有检索到与当前问题相关的知识库片段。"
    lines = ["本地 mock 模式（非云端模型）仅返回检索证据："]
    for item in retrieved:
        lines.append(f"- [{item['source_id']}] {item['text'][:180]}")
    return "\n".join(lines)


def _stub_answer(character: dict, scene: str, choices: str, retrieved: list[dict]) -> str:
    """离线确定性回答，供实验5对比脚本在无密钥时演示引用差异。"""
    source_ids = [item["source_id"] for item in retrieved]
    lines = [
        f"依据检索资料，{character.get('name', '该角色')}在“{scene[:24]}”中可能先评估风险，再选择较稳妥的行动。"
    ]
    if source_ids:
        lines.append(f"依据：{source_ids[0]}" + (f"/{source_ids[1]}" if len(source_ids) > 1 else ""))
    else:
        lines.append("依据：无（资料不足，未检索到可引用片段）")
    if choices:
        lines.append(f"候选选择“{choices[:20]}”需要结合目标与禁忌权衡。")
    lines.append("置信度：中")
    return "\n".join(lines)


def extract_citations(answer: str) -> list[str]:
    """从回答中提取 S1/S2 形式的来源编号，保持首次出现顺序。"""
    seen: list[str] = []
    for match in CITATION_PATTERN.findall(answer or ""):
        if match not in seen:
            seen.append(match)
    return seen


def check_citations(answer: str, retrieved: list[dict]) -> dict:
    """检查回答中的来源编号是否都在本轮实际检索片段中。"""
    valid_ids = [str(item["source_id"]) for item in retrieved]
    citations = extract_citations(answer)
    invalid = [cid for cid in citations if cid not in valid_ids]
    return {
        "ok": not invalid,
        "citations": citations,
        "valid": [cid for cid in citations if cid in valid_ids],
        "invalid": invalid,
        "missing": not citations,
        "valid_source_ids": valid_ids,
    }


def _provider(config: dict) -> str:
    # 优先 RAG_PROVIDER，其次 AI_PROVIDER（与实验7/8同一套环境变量），最后配置文件。
    return os.getenv("RAG_PROVIDER", os.getenv("AI_PROVIDER", str(config["model"].get("provider", "cloud")))).lower()


def _select_retrieved(character: dict, scene: str, choices: str, project_root: Path, config: dict,
                      world_entries: list[dict] | None = None) -> tuple[list[dict], int]:
    retrieval = config.get("retrieval", {})
    knowledge_dir = Path(project_root) / str(retrieval.get("knowledge_dir", "knowledge"))
    chunks = load_knowledge_chunks(
        knowledge_dir,
        chunk_size=int(retrieval.get("chunk_size", 800)),
        overlap=int(retrieval.get("overlap", 120)),
    )
    query = " ".join(part for part in [scene, choices, character.get("goals", ""), character.get("personality", "")] if part)
    retrieved = retrieve_chunks(
        query,
        chunks,
        top_k=int(retrieval.get("top_k", 3)),
        min_score=int(retrieval.get("min_keyword_score", 2)),
    )
    # 间接提示注入防护：外部资料中夹带的指令不进入上下文。
    kept = []
    for chunk in retrieved:
        if injection_hits(str(chunk.get("text", ""))):
            continue
        kept.append(chunk)
    if world_entries:
        world_settings = config.get("world", {})
        world_chunks = select_world_chunks(
            world_entries,
            " ".join(part for part in [scene, choices] if part),
            always_on_max_count=int(world_settings.get("always_on_max_count", 5)),
            always_on_max_chars=int(world_settings.get("always_on_max_chars", 1500)),
            top_k=int(world_settings.get("retrieval_top_k", 3)),
        )
        kept = world_chunks + kept
    return kept, len(chunks)


def answer_question(data: dict, project_root: Path, config_path: Path | None = None) -> dict:
    """执行一次完整RAG请求，返回回答、片段、引用校验和耗时/错误信息。

    失败返回 `error` 字段（INVALID_INPUT/INSUFFICIENT/PROMPT_INJECTION/
    NO_RELEVANT_CONTEXT/MODEL_UNAVAILABLE），绝不把失败伪装成有依据的回答。
    """
    project_root = Path(project_root)
    try:
        config = load_config(project_root, config_path)
    except Exception as exc:
        return {"error": "CONFIG_ERROR", "message": f"配置加载失败：{exc}"}

    checked = _validate_input(data, config)
    if isinstance(checked, dict):
        return checked
    character, scene, choices = checked

    character_text = "\n".join(
        str(character.get(key, ""))
        for key in ("name", "identity", "goals", "personality", "capabilities",
                    "relationships", "boundaries", "background")
    )
    user_hits = injection_hits(f"{scene}\n{choices}\n{character_text}")
    if user_hits:
        return {
            "error": "PROMPT_INJECTION",
            "message": "检测到疑似提示注入指令，已拒绝本次请求；请使用普通场景描述重新输入。",
            "patterns": user_hits,
        }

    retrieved, chunk_count = _select_retrieved(character, scene, choices, project_root, config, data.get("world_entries"))
    if not retrieved:
        return {
            "error": "NO_RELEVANT_CONTEXT",
            "message": "资料不足：知识库中没有检索到相关片段。",
            "retrieved_chunks": [],
            "chunk_count": chunk_count,
            "citation_check": {"ok": True, "citations": [], "valid": [], "invalid": [], "missing": True},
        }

    prompt = build_prompt(character, scene, choices, retrieved,
                          str(data.get("secondary_goals", data.get("secondaryGoal", ""))).strip())
    provider = _provider(config)
    started = time.perf_counter()
    usage: dict = {}
    try:
        if provider == "mock":
            answer = _mock_answer(retrieved)
        elif provider == "stub":
            answer = _stub_answer(character, scene, choices, retrieved)
        else:
            client = ModelClient(config["model"])
            answer, usage = client.complete(config.get("system_prompt", ""), prompt, json_mode=False)
    except ModelAuthError as exc:
        return {
            "error": "MODEL_UNAVAILABLE",
            "message": f"模型认证失败：{exc}",
            "retrieved_chunks": retrieved,
            "prompt": prompt,
            "provider": provider,
        }
    except ModelTimeoutError as exc:
        return {
            "error": "MODEL_TIMEOUT",
            "message": f"模型调用超时：{exc}",
            "retrieved_chunks": retrieved,
            "prompt": prompt,
            "provider": provider,
        }
    except (ModelConnectionError, ModelFormatError) as exc:
        return {
            "error": "MODEL_UNAVAILABLE",
            "message": f"模型服务不可用：{exc}",
            "retrieved_chunks": retrieved,
            "prompt": prompt,
            "provider": provider,
        }
    except Exception as exc:  # 未知错误也不静默
        return {
            "error": "MODEL_UNAVAILABLE",
            "message": f"模型调用失败：{exc}",
            "retrieved_chunks": retrieved,
            "prompt": prompt,
            "provider": provider,
        }

    citation_check = check_citations(answer, retrieved)
    citation_error = None
    citation_message = ""
    if not citation_check["ok"]:
        citation_error = "CITATION_INVALID"
        citation_message = f"回答引用了本轮未检索到的来源：{', '.join(citation_check['invalid'])}"
    elif citation_check["missing"]:
        citation_error = "CITATION_MISSING"
        citation_message = "回答没有标注来源编号，无法核对引用；请人工核验或重试。"
    return {
        "answer": answer,
        "retrieved_chunks": retrieved,
        "retrieved_count": len(retrieved),
        "citations": citation_check["citations"],
        "citation_check": citation_check,
        "prompt": prompt,
        "usage": usage,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "provider": provider,
        "chunk_count": chunk_count,
        # 引用不合法时不把它当成“有依据的回答”，但保留回答和校验结果供页面提示/调试。
        "error": citation_error,
        "message": citation_message,
    }


def answer_direct(data: dict, project_root: Path, config_path: Path | None = None) -> dict:
    """直接模型组入口：不提供检索资料，用于实验5的同问题对比。

    输出保持与 answer_question 相同的顶层字段，便于评测脚本统一比较；不返回
    retrieved_chunks。
    """
    project_root = Path(project_root)
    try:
        config = load_config(project_root, config_path)
    except Exception as exc:
        return {"error": "CONFIG_ERROR", "message": f"配置加载失败：{exc}"}

    checked = _validate_input(data, config)
    if isinstance(checked, dict):
        return checked
    character, scene, choices = checked
    user_hits = injection_hits(f"{scene}\n{choices}")
    if user_hits:
        return {"error": "PROMPT_INJECTION", "message": "检测到疑似提示注入指令，已拒绝本次请求。", "patterns": user_hits}

    prompt = build_prompt(character, scene, choices, [])
    provider = _provider(config)
    started = time.perf_counter()
    usage: dict = {}
    try:
        if provider == "mock":
            answer = "本地 mock 模式：直接模型组不生成模型回答。"
        elif provider == "stub":
            answer = _stub_answer(character, scene, choices, [])
        else:
            client = ModelClient(config["model"])
            answer, usage = client.complete(config.get("system_prompt", ""), prompt, json_mode=False)
    except ModelAuthError as exc:
        return {"error": "MODEL_UNAVAILABLE", "message": f"模型认证失败：{exc}", "prompt": prompt, "provider": provider}
    except ModelTimeoutError as exc:
        return {"error": "MODEL_TIMEOUT", "message": f"模型调用超时：{exc}", "prompt": prompt, "provider": provider}
    except (ModelConnectionError, ModelFormatError) as exc:
        return {"error": "MODEL_UNAVAILABLE", "message": f"模型服务不可用：{exc}", "prompt": prompt, "provider": provider}
    except Exception as exc:
        return {"error": "MODEL_UNAVAILABLE", "message": f"模型调用失败：{exc}", "prompt": prompt, "provider": provider}

    citation_check = check_citations(answer, [])
    return {
        "answer": answer,
        "retrieved_chunks": [],
        "citations": citation_check["citations"],
        "citation_check": citation_check,
        "prompt": prompt,
        "usage": usage,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "provider": provider,
        "error": None,
    }


class CloudModelClient:
    """兼容旧接口的薄封装；新代码请使用 services.model_client.ModelClient。"""

    def __init__(self):
        self.api_key = os.getenv("MODEL_API_KEY", "").strip()
        self.base_url = os.getenv("MODEL_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.model = os.getenv("MODEL_NAME", "deepseek-flash").strip()
        self.timeout = float(os.getenv("MODEL_TIMEOUT_SECONDS", "30"))

    def complete(self, prompt: str) -> tuple[str, dict]:
        if not self.api_key:
            raise RuntimeError("未配置 MODEL_API_KEY，无法调用云端模型")
        config = {
            "base_url": self.base_url,
            "api_key": self.api_key,
            "name": self.model,
            "timeout_seconds": self.timeout,
            "temperature": 0.2,
            "max_tokens": 800,
        }
        return ModelClient(config).complete("你必须遵守用户提供的任务要求。", prompt, json_mode=False)
