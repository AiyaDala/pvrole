"""RAG最小链路：检索 -> 上下文组织 -> 可选云端模型调用 -> 引用校验。

云端调用采用 OpenAI Chat Completions 兼容格式，仅在配置 MODEL_API_KEY 后启用。
没有配置密钥时可以使用 RAG_PROVIDER=mock 做本地链路演示；mock 不是云端模型。
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from services.knowledge_base import load_knowledge_chunks


TOKEN_PATTERN = re.compile(r"[a-z0-9_]+")
HAN_PATTERN = re.compile(r"[\u4e00-\u9fff]")


def _tokens(text: str) -> list[str]:
    """中文用二元组(bigram)分词、英文/数字用整词，减少单字误命中。

    单字分词会让“的/是/如/何”这类字让无关问题也命中知识库，导致“资料不足”判断失效；
    改为二元组后，“保护妹妹/城主/谨慎/谈判”等多字词仍能命中，而“量子纠错码/股票涨跌”
    等无关问题不再与角色设定资料产生无意义重合。

    注意：TOKEN_PATTERN.findall 返回的是字符串；只要场景里出现英文或数字就会进入该
    分支，必须用 finditer 取 match 对象，否则会抛 AttributeError 并让接口 500。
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


def build_prompt(character: dict, scene: str, choices: str, retrieved: list[dict]) -> str:
    """把任务要求、用户问题和来源片段分区，降低上下文混淆。"""
    source_text = "\n\n".join(
        f"[{item['source_id']}] {item['source_file']} / {item['title']}\n{item['text']}"
        for item in retrieved
    ) or "（没有检索到相关资料）"
    return f"""【任务要求】
你是角色行为预测工具的创作辅助器。只根据角色档案、当前场景和检索资料，提出最多3个可能行为。
每条包含行为、理由、依据来源编号和置信度。不得把可能性写成确定事实；资料不足时明确写“资料不足”，不得编造引用。

【角色档案】
名称：{character.get('name', '')}
身份：{character.get('identity', '')}
目标：{character.get('goals', '')}
性格：{character.get('personality', '')}
关系：{character.get('relationships', '')}
价值观：{character.get('values', character.get('values_text', ''))}
禁忌行为：{character.get('forbiddenActions', character.get('forbidden_actions', ''))}

【当前问题】
场景：{scene}
候选选择：{choices or '未提供'}

【检索资料】
{source_text}

【输出格式】
1. 行为：...
   理由：...
   依据：S1/S2/无
   置信度：高/中/低"""


class CloudModelClient:
    """最小 OpenAI 兼容客户端，使用标准库避免新增依赖。"""

    def __init__(self):
        self.api_key = os.getenv("MODEL_API_KEY", "").strip()
        self.base_url = os.getenv("MODEL_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        # 当前实验使用 deepseek-flash；如服务商要求其他模型标识，可通过 MODEL_NAME 覆盖。
        self.model = os.getenv("MODEL_NAME", "deepseek-flash").strip()
        self.timeout = float(os.getenv("MODEL_TIMEOUT_SECONDS", "30"))

    def complete(self, prompt: str) -> tuple[str, dict]:
        if not self.api_key:
            raise RuntimeError("未配置 MODEL_API_KEY，无法调用云端模型")
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "你必须遵守用户提供的任务要求。"},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
        }
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"模型接口返回 HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"模型接口连接失败或超时：{exc}") from exc

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("模型返回格式无法解析") from exc
        return content, body.get("usage", {})


def _mock_answer(retrieved: list[dict]) -> str:
    """本地演示模式：只摘录证据，不冒充LLM生成。"""
    if not retrieved:
        return "资料不足：没有检索到与当前问题相关的知识库片段。"
    lines = ["本地 mock 模式（非云端模型）仅返回检索证据："]
    for item in retrieved:
        lines.append(f"- [{item['source_id']}] {item['text'][:180]}")
    return "\n".join(lines)


def answer_question(data: dict, project_root: Path) -> dict:
    """执行一次完整RAG请求，返回回答、片段、耗时和错误信息。"""
    character = data.get("character") or {}
    scene = str(data.get("scene", "")).strip()
    choices = str(data.get("choices", "")).strip()
    if not scene:
        return {"error": "INVALID_INPUT", "message": "请输入当前场景或角色面临的问题"}

    chunks = load_knowledge_chunks(Path(project_root) / "knowledge")
    query = " ".join(
        [scene, choices, str(character.get("goals", "")), str(character.get("personality", ""))]
    )
    top_k = max(1, min(int(data.get("top_k", 3)), 8))
    retrieved = retrieve_chunks(query, chunks, top_k=top_k)
    if not retrieved:
        return {
            "error": "NO_RELEVANT_CONTEXT",
            "message": "资料不足：知识库中没有检索到相关片段。",
            "retrieved_chunks": [],
        }

    prompt = build_prompt(character, scene, choices, retrieved)
    provider = os.getenv("RAG_PROVIDER", "cloud").lower()
    started = time.perf_counter()
    try:
        if provider == "mock":
            answer, usage = _mock_answer(retrieved), {}
        else:
            answer, usage = CloudModelClient().complete(prompt)
    except RuntimeError as exc:
        return {
            "error": "MODEL_UNAVAILABLE",
            "message": str(exc),
            "retrieved_chunks": retrieved,
            "prompt": prompt,
        }

    return {
        "answer": answer,
        "retrieved_chunks": retrieved,
        "prompt": prompt,
        "usage": usage,
        "latency_ms": round((time.perf_counter() - started) * 1000, 2),
        "provider": provider,
    }

