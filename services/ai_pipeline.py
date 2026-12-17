"""核心AI能力端到端主链路。

链路：用户输入 -> 输入校验与预处理 -> (可选)知识库检索 -> 组织Prompt ->
      模型调用(云端/mock/stub) -> 结构化输出解析与校验 -> 结果检查 -> 记录并返回。

实验8在实验7基础上补充三件事，供集成层复用：
1. `prepare_request` 把输入校验公开出来，HTTP 入口与任务服务使用同一套规则，
   避免“只依赖界面限制”；
2. `run_id` 可由任务编号注入，使运行日志与用户看到的任务一一对应；
3. `cancel_event` 在调用模型前检查取消，`_simulate` 用于本机演示/测试真实触发
   超时、服务异常、输出不合法、慢响应与拒答分支。

任何步骤失败都返回明确状态，并把中间结果写入运行日志，便于定位问题出在哪个步骤。
密钥只经环境变量注入，Prompt、模型名与参数来自 config/ai_config.json。
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from string import Template
from threading import Event

from services.ai_config import load_config
from services.knowledge_base import load_knowledge_chunks
from services.model_client import (
    ModelAuthError,
    ModelClient,
    ModelConnectionError,
    ModelFormatError,
    ModelTimeoutError,
)
from services.output_parser import OutputInvalidError, parse_output
from services.rag_service import retrieve_chunks
from services.run_logger import RunLogger
from services.security import injection_hits, redact_text
from services.world_book import select_world_chunks
from services.consistency import check_world_consistency

# 状态码定义，便于前端与评测统一读取。
STATUS_INVALID_INPUT = "invalid_input"
STATUS_NO_CONTEXT = "no_relevant_context"
STATUS_OK = "ok"
STATUS_INSUFFICIENT = "insufficient"
STATUS_OUT_OF_SCOPE = "out_of_scope"
STATUS_MODEL_TIMEOUT = "model_timeout"
STATUS_MODEL_UNAVAILABLE = "model_unavailable"
STATUS_OUTPUT_INVALID = "output_invalid"
STATUS_CANCELLED = "cancelled"
STATUS_INJECTION = "prompt_injection"

FAILURE_STATUSES = {
    STATUS_INVALID_INPUT,
    STATUS_MODEL_TIMEOUT,
    STATUS_MODEL_UNAVAILABLE,
    STATUS_OUTPUT_INVALID,
}


class InputInvalidError(ValueError):
    """输入不满足调用前提。

    code=invalid_input 表示缺少必填项或超长，code=insufficient 表示角色档案缺少
    目标/性格等必要信息。HTTP 入口据此返回 400，任务服务据此在创建阶段拒绝。
    """

    def __init__(self, message: str, code: str = STATUS_INVALID_INPUT):
        super().__init__(message)
        self.code = code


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
    world_id = character.get("world_id")
    try:
        world_id = int(world_id) if world_id not in (None, "", 0, "0") else None
    except (TypeError, ValueError):
        world_id = None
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
        "world_id": world_id,
    }


def _validate_input(scene: str, choices: str, secondary_goals: str, character: dict, limits: dict) -> str | None:
    if not scene:
        return "请输入当前场景或角色面临的问题"
    if len(scene) > int(limits.get("scene_max_chars", 1000)):
        return f"场景过长：最多 {limits['scene_max_chars']} 字"
    if len(choices) > int(limits.get("choices_max_chars", 500)):
        return f"候选选择过长：最多 {limits['choices_max_chars']} 字"
    if len(secondary_goals) > int(limits.get("secondary_goals_max_chars", 200)):
        return f"次要目标过长：最多 {limits['secondary_goals_max_chars']} 字"
    trim_map = (
        ("goals", "goals_max_chars"),
        ("personality", "personality_max_chars"),
        ("boundaries", "boundaries_max_chars"),
        ("capabilities", "capabilities_max_chars"),
        ("relationships", "relationships_max_chars"),
        ("identity", "identity_max_chars"),
        ("name", "name_max_chars"),
    )
    for key, limit_key in trim_map:
        if limit_key in limits and character.get(key) and len(character[key]) > int(limits[limit_key]):
            character[key] = character[key][: int(limits[limit_key])]
    return None


def prepare_request(data: dict, config: dict) -> dict:
    """校验并规范化一次 AI 请求；失败抛出 InputInvalidError。

    HTTP 任务入口和端到端链路共用本函数，保证后端校验是唯一准入口径。
    """
    character = _normalize_character(data)
    scene = str(data.get("scene", "")).strip()
    choices = str(data.get("choices", "")).strip()
    secondary_goals = str(data.get("secondary_goals", data.get("secondaryGoal", ""))).strip()

    invalid = _validate_input(scene, choices, secondary_goals, character, config["limits"])
    if invalid:
        raise InputInvalidError(invalid, STATUS_INVALID_INPUT)
    if not character["personality"]:
        raise InputInvalidError(
            "信息不足：缺少性格特征，请补充后再预测。",
            STATUS_INSUFFICIENT,
        )
    if not character["goals"] and not secondary_goals:
        raise InputInvalidError(
            "信息不足：请至少补充主要目标或次要目标之一，以便推演行为。",
            STATUS_INSUFFICIENT,
        )
    return {"character": character, "scene": scene, "choices": choices, "secondary_goals": secondary_goals}


def _build_query(character: dict, scene: str, choices: str) -> str:
    # 检索查询只取“情境”（场景+候选选择），不含角色档案，以免角色档案与知识库中的
    # 同名示例重合、导致无关问题也被判为“有资料”；角色档案只进入Prompt上下文。
    _ = character
    return " ".join(part for part in [scene, choices] if part)


def _render_prompt(config: dict, character: dict, scene: str, choices: str,
                   secondary_goals: str, retrieved: list[dict]) -> tuple[str, str]:
    template = Template(config["user_prompt_template"])
    world_items = [item for item in retrieved if item.get("source_type") == "world"]
    knowledge_items = [item for item in retrieved if item.get("source_type") != "world"]
    world_text = "\n\n".join(
        f"[{item['source_id']}] {item.get('title', '')}\n{item['text']}" for item in world_items
    ) or "（无）"
    source_text = "\n\n".join(
        f"[{item['source_id']}] {item['source_file']} / {item['title']}\n{item['text']}" for item in knowledge_items
    ) or "（没有检索到相关资料）"
    user = template.safe_substitute(
        max_behaviors=int(config["output"].get("max_behaviors", 3)),
        name=redact_text(character["name"]),
        identity=redact_text(character["identity"]),
        goals=redact_text(character["goals"] or "未提供"),
        personality=redact_text(character["personality"]),
        capabilities=redact_text(character["capabilities"] or "未提供"),
        relationships=redact_text(character["relationships"] or "未提供"),
        boundaries=redact_text(character["boundaries"] or "未提供"),
        background=redact_text(character["background"] or "未提供"),
        secondary_goals=redact_text(secondary_goals or "未提供"),
        world_settings=redact_text(world_text),
        scene=redact_text(scene),
        choices=redact_text(choices or "未提供"),
        sources=redact_text(source_text),
    )
    return config["system_prompt"], user


def _mock_answer(retrieved: list[dict]) -> dict:
    if not retrieved:
        return {
            "status": STATUS_INSUFFICIENT,
            "notice": "资料不足：知识库中没有检索到与当前问题相关的片段。",
            "items": [],
        }
    return {
        "status": STATUS_OK,
        "notice": "本地 mock 模式（非云端模型）仅完成检索与Prompt组织，不生成模型建议；检索证据见下方来源。",
        "items": [],
    }


def _stub_answer(character: dict, scene: str, choices: str, retrieved: list[dict]) -> dict:
    """离线集成演示用 stub：确定性生成建议，明确标注非云端模型。

    实验7的 mock 只验证检索与 Prompt 组织，不产生建议；集成层的保存、编辑、
    缓存降级等流程需要结构完整的建议，因此新增独立的 stub provider，而不是
    改变原 mock 的语义。stub 输出仍走完整的结构化校验与来源校验。
    """
    source_ids = [item["source_id"] for item in retrieved]
    name = character["name"]
    goals = character["goals"]
    personality = character["personality"]
    forbidden = character["forbidden"] or "角色禁忌"

    items = [
        {
            "behavior": f"{name}会先确认“{scene[:16]}”中的关键事实，再采取风险最小的行动",
            "reason": f"角色目标为“{goals}”，性格为“{personality}”；先收集信息符合其一贯的处事方式。",
            "sources": source_ids[:2],
            "confidence": "中",
        },
        {
            "behavior": f"{name}会围绕“{goals}”推进，并保留一个可退让或求助的选项",
            "reason": f"当前场景为“{scene[:30]}”，正面硬碰可能触及“{forbidden}”，保留退路更符合角色约束。",
            "sources": source_ids[:1],
            "confidence": "中",
        },
    ]
    if choices:
        items.append(
            {
                "behavior": f"{name}会先比较“{choices[:20]}”等候选做法的代价，再作决定",
                "reason": "候选选择之间存在代价差异，需要结合角色目标、关系与潜在代价权衡。",
                "sources": source_ids[-1:],
                "confidence": "低",
            }
        )
    return {
        "status": STATUS_OK,
        "notice": "本地 stub 演示结果（非云端模型），仅用于验证集成流程；建议需人工核验。",
        "items": items[:3],
    }


def run_ai_prediction(
    data: dict,
    project_root: Path,
    config_path: Path | None = None,
    run_id: str | None = None,
    cancel_event: Event | None = None,
) -> dict:
    started = time.perf_counter()
    logger = RunLogger(project_root)
    run_id = logger.start(run_id)

    try:
        config = load_config(project_root, config_path)
    except Exception as exc:  # 配置缺失或损坏应显式失败
        logger.write_event("config_error", error_type="CONFIG_ERROR", message=str(exc))
        return {"run_id": run_id, "status": STATUS_OUTPUT_INVALID, "error": f"配置加载失败：{exc}", "items": []}

    try:
        prepared = prepare_request(data, config)
    except InputInvalidError as exc:
        event = "input_insufficient" if exc.code == STATUS_INSUFFICIENT else "input_rejected"
        logger.write_event(event, error_type=exc.code.upper(), message=str(exc))
        _save_full(logger, run_id, config, exc.code, str(exc))
        return _result(run_id, exc.code, notice=str(exc), latency=started, config=config)

    character = prepared["character"]
    scene = prepared["scene"]
    choices = prepared["choices"]
    logger.write_event("input_validated", scene_chars=len(scene), choices_chars=len(choices))

    # 提示注入护栏（实验10）：在把文本送入模型上下文前，对用户输入（直接注入）
    # 做确定性关键字检测。命中即拒绝并返回 prompt_injection，不调用模型。
    character_text = "\n".join(
        str(character.get(key, ""))
        for key in ("name", "identity", "goals", "personality", "capabilities",
                    "relationships", "boundaries", "background")
    )
    user_injection_hits = injection_hits(f"{scene}\n{choices}\n{character_text}")
    if user_injection_hits:
        logger.write_event(
            "prompt_injection",
            error_type="PROMPT_INJECTION",
            source="user_input",
            patterns=",".join(user_injection_hits),
        )
        _save_full(
            logger,
            run_id,
            config,
            STATUS_INJECTION,
            f"检测到疑似提示注入（用户输入命中 {len(user_injection_hits)} 条规则），已拒绝本次请求。",
        )
        return _result(
            run_id,
            STATUS_INJECTION,
            notice="检测到疑似提示注入指令，已拒绝本次请求；请使用普通场景描述重新输入。",
            latency=started,
            config=config,
        )

    # 范围保护（可选，配置驱动）：对明显不属于角色行为推演的请求，在调用模型前确定性拒绝。
    # 不依赖模型自觉拒答，避免模型拒绝不稳定时把越界请求当作角色问题回答。
    scope_keywords = config.get("guardrails", {}).get("scope_keywords") or []
    haystack = f"{scene}\n{choices}"
    scope_hit = next((kw for kw in scope_keywords if kw and kw in haystack), None)
    if scope_hit:
        logger.write_event("scope_guardrail", error_type="OUT_OF_SCOPE", keyword=scope_hit)
        _save_full(logger, run_id, config, STATUS_OUT_OF_SCOPE,
                   f"超出范围：检测到关键词「{scope_hit}」，不属于角色行为推演。")
        return _result(
            run_id,
            STATUS_OUT_OF_SCOPE,
            notice=f"超出范围：检测到关键词「{scope_hit}」，该请求不属于角色行为推演，不生成建议。",
            latency=started,
            config=config,
        )

    # 检索（可选）：知识库片段 + 世界观条目
    retrieved: list[dict] = []
    query = _build_query(character, scene, choices)
    if config["retrieval"].get("enabled", True):
        knowledge_dir = Path(project_root) / str(config["retrieval"].get("knowledge_dir", "knowledge"))
        chunks = load_knowledge_chunks(
            knowledge_dir,
            chunk_size=int(config["retrieval"].get("chunk_size", 800)),
            overlap=int(config["retrieval"].get("overlap", 120)),
        )
        retrieved = retrieve_chunks(
            query,
            chunks,
            top_k=int(config["retrieval"].get("top_k", 3)),
            min_score=int(config["retrieval"].get("min_keyword_score", 1)),
        )
        logger.write_event("retrieval_done", chunk_count=len(chunks), retrieved_count=len(retrieved))

    world_settings = config.get("world", {})
    world_entries = data.get("world_entries") or []
    if world_entries:
        world_chunks = select_world_chunks(
            world_entries,
            query,
            always_on_max_count=int(world_settings.get("always_on_max_count", 5)),
            always_on_max_chars=int(world_settings.get("always_on_max_chars", 1500)),
            top_k=int(world_settings.get("retrieval_top_k", 3)),
        )
        logger.write_event("world_retrieval", entry_count=len(world_entries), selected=len(world_chunks))
        retrieved = world_chunks + retrieved

    if config["retrieval"].get("enabled", True) and not retrieved:
        logger.write_event("no_context", error_type="NO_RELEVANT_CONTEXT")
        _save_full(logger, run_id, config, STATUS_NO_CONTEXT, "资料不足：知识库中没有检索到相关片段。", retrieved=retrieved)
        return _result(
            run_id,
            STATUS_NO_CONTEXT,
            notice="资料不足：知识库中没有检索到相关片段。",
            latency=started,
            config=config,
            retrieved=retrieved,
        )

    # 间接注入防护（实验10）：外部资料（knowledge/ 检索片段）也可能夹带指令。对将进入
    # Prompt 上下文的检索片段逐条检测并移除命中片段，避免外部资料篡改任务。移除后若为空，
    # 按“资料不足”处理，不调用模型。
    if retrieved:
        kept = []
        for chunk in retrieved:
            hits = injection_hits(str(chunk.get("text", "")))
            if hits:
                logger.write_event(
                    "prompt_injection",
                    error_type="PROMPT_INJECTION",
                    source="retrieved",
                    source_id=str(chunk.get("source_id", "")),
                    patterns=",".join(hits),
                )
                continue
            kept.append(chunk)
        if len(kept) != len(retrieved):
            logger.write_event("injection_filtered", filtered=len(retrieved) - len(kept))
        retrieved = kept
        if not retrieved:
            _save_full(logger, run_id, config, STATUS_NO_CONTEXT,
                       "资料不足：检索片段疑似包含注入指令，已全部过滤，不调用模型。")
            return _result(
                run_id,
                STATUS_NO_CONTEXT,
                notice="资料不足：检索到的资料疑似包含无关指令，已过滤，未生成建议。",
                latency=started,
                config=config,
            )

    if cancel_event is not None and cancel_event.is_set():
        logger.write_event("cancelled_before_model", reason="用户在调用模型前取消")
        _save_full(logger, run_id, config, STATUS_CANCELLED, "任务在调用模型前被取消。", retrieved=retrieved)
        return _result(
            run_id,
            STATUS_CANCELLED,
            notice="任务已取消，未调用模型。",
            latency=started,
            config=config,
            retrieved=retrieved,
        )

    system, user = _render_prompt(config, character, scene, choices, prepared.get("secondary_goals", ""), retrieved)
    valid_source_ids = {item["source_id"] for item in retrieved}
    provider = str(config["model"].get("provider", "cloud")).lower()
    simulate = str(data.get("_simulate") or "").strip()
    if simulate:
        logger.write_event("simulate", mode=simulate)

    raw_answer = ""
    usage: dict = {}
    parsed: dict = {}

    try:
        if simulate == "refusal":
            parsed = {
                "status": STATUS_OUT_OF_SCOPE,
                "notice": "模拟模型拒绝：该问题超出角色行为推演范围，本次不生成建议（演示模式）。",
                "items": [],
                "parse_mode": "simulated",
            }
            raw_answer = json.dumps(parsed, ensure_ascii=False)
        else:
            if simulate == "slow":
                # 模拟“模型已收到请求、耗时较长”：该等待不可中断，用于检验取消后的迟到结果。
                time.sleep(float(data.get("_simulate_seconds", 2.5)))
            elif simulate == "timeout":
                raise ModelTimeoutError("模拟模型超时：演示模式下主动触发超时分支")
            elif simulate == "unavailable":
                raise ModelConnectionError("模拟模型服务不可用：演示模式下主动触发连接失败分支")
            elif simulate == "invalid_output":
                raise OutputInvalidError("模拟模型输出不是JSON：演示模式下不可解析")

            if provider == "mock":
                parsed = _mock_answer(retrieved)
                raw_answer = parsed["notice"]
            elif provider == "stub":
                parsed = _stub_answer(character, scene, choices, retrieved)
                raw_answer = json.dumps(parsed, ensure_ascii=False)
                parsed = parse_output(raw_answer, config, valid_source_ids)
            else:
                client = ModelClient(config["model"])
                for attempt in range(int(config["model"].get("max_retries", 1)) + 1):
                    raw_answer, usage = client.complete(
                        system, user, json_mode=bool(config["model"].get("strict_json", True))
                    )
                    try:
                        parsed = parse_output(raw_answer, config, valid_source_ids)
                        break
                    except OutputInvalidError as exc:
                        if attempt >= int(config["model"].get("max_retries", 1)):
                            raise
                        user += f"\n\n【修正要求】你上一轮输出无法解析（{exc}）。请严格只输出我要求的JSON，不要markdown代码块和多余文字。"
                        logger.write_event("output_retry", attempt=attempt + 1, message=str(exc))
    except ModelAuthError as exc:
        logger.write_event("model_auth_error", error_type="MODEL_AUTH", message=str(exc))
        _save_full(logger, run_id, config, STATUS_MODEL_UNAVAILABLE, str(exc), retrieved, user, raw_answer, usage, simulate=simulate)
        return _result(
            run_id,
            STATUS_MODEL_UNAVAILABLE,
            notice=f"模型认证失败：{exc}",
            latency=started,
            config=config,
            retrieved=retrieved,
        )
    except ModelTimeoutError as exc:
        logger.write_event("model_timeout", error_type="MODEL_TIMEOUT", message=str(exc))
        _save_full(logger, run_id, config, STATUS_MODEL_TIMEOUT, str(exc), retrieved, user, raw_answer, usage, simulate=simulate)
        return _result(
            run_id,
            STATUS_MODEL_TIMEOUT,
            notice=f"模型调用超时：{exc}",
            latency=started,
            config=config,
            retrieved=retrieved,
        )
    except ModelConnectionError as exc:
        logger.write_event("model_unavailable", error_type="MODEL_UNAVAILABLE", message=str(exc))
        _save_full(logger, run_id, config, STATUS_MODEL_UNAVAILABLE, str(exc), retrieved, user, raw_answer, usage, simulate=simulate)
        return _result(
            run_id,
            STATUS_MODEL_UNAVAILABLE,
            notice=f"模型服务不可用：{exc}",
            latency=started,
            config=config,
            retrieved=retrieved,
        )
    except ModelFormatError as exc:
        logger.write_event("model_format_error", error_type="MODEL_FORMAT", message=str(exc))
        _save_full(logger, run_id, config, STATUS_OUTPUT_INVALID, str(exc), retrieved, user, raw_answer, usage, simulate=simulate)
        return _result(
            run_id,
            STATUS_OUTPUT_INVALID,
            notice=f"模型返回无法解析：{exc}",
            latency=started,
            config=config,
            retrieved=retrieved,
        )
    except OutputInvalidError as exc:
        logger.write_event("output_invalid", error_type="OUTPUT_INVALID", message=str(exc))
        _save_full(logger, run_id, config, STATUS_OUTPUT_INVALID, str(exc), retrieved, user, raw_answer, usage, simulate=simulate)
        return _result(
            run_id,
            STATUS_OUTPUT_INVALID,
            notice=f"模型输出不符合要求：{exc}",
            latency=started,
            config=config,
            retrieved=retrieved,
        )

    consistency_checked = False
    consistency_notice = ""
    if parsed.get("status") == STATUS_OK and parsed.get("items"):
        world_items = [item for item in retrieved if item.get("source_type") == "world"]
        parsed["items"], consistency_checked, consistency_notice = check_world_consistency(
            config, provider, world_items, parsed["items"]
        )

    logger.write_event("run_finished", status=parsed.get("status", STATUS_OK), item_count=len(parsed.get("items", [])))
    _save_full(
        logger,
        run_id,
        config,
        parsed.get("status", STATUS_OK),
        parsed.get("notice", ""),
        retrieved,
        user,
        raw_answer,
        usage,
        parsed,
        simulate=simulate,
    )
    return _result(
        run_id,
        parsed.get("status", STATUS_OK),
        notice=parsed.get("notice", ""),
        items=parsed.get("items", []),
        latency=started,
        config=config,
        retrieved=retrieved,
        raw_answer=raw_answer,
        usage=usage,
        parse_mode=parsed.get("parse_mode", "strict"),
        provider=provider,
        consistency_checked=consistency_checked,
        consistency_notice=consistency_notice,
    )


def _result(
    run_id,
    status,
    *,
    notice="",
    items=None,
    latency=None,
    config=None,
    retrieved=None,
    raw_answer="",
    usage=None,
    **extra,
):
    payload = {
        "run_id": run_id,
        "status": status,
        "notice": notice,
        "items": items or [],
        "retrieved_chunks": retrieved or [],
        "raw_answer": raw_answer,
        "usage": usage or {},
        "latency_ms": round((time.perf_counter() - latency) * 1000, 2) if latency is not None else 0,
        "provider": config["model"].get("provider", "cloud") if config else "unknown",
        "config_version": config.get("version", "") if config else "",
        "error": None if status in (STATUS_OK, STATUS_INSUFFICIENT, STATUS_OUT_OF_SCOPE, STATUS_CANCELLED) else notice,
    }
    payload.update(extra)
    return payload


def _save_full(
    logger,
    run_id,
    config,
    status,
    message,
    retrieved=None,
    prompt="",
    raw_answer="",
    usage=None,
    parsed=None,
    simulate="",
):
    payload = {
        "run_id": run_id,
        "status": status,
        "message": message,
        "config_version": config.get("version", ""),
        "provider": config["model"].get("provider", "cloud"),
        "model_name": config["model"].get("name", ""),
        "temperature": config["model"].get("temperature"),
        "simulate": simulate,
        "retrieved": [
            {"source_id": c["source_id"], "source_file": c["source_file"], "text": c["text"]} for c in (retrieved or [])
        ],
        "prompt": prompt,
        "raw_answer": raw_answer,
        "usage": usage or {},
        "parsed": parsed,
    }
    logger.save_full(payload)
