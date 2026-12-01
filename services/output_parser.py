"""结构化输出解析与校验。

把模型返回文本解析为统一结构，并按配置校验字段、条数、置信度与来源编号。
strict_json=True 时要求严格JSON并在失败时抛出 OUTPUT_INVALID；
strict_json=False 时宽容降级为按行提取，标记 parse_mode=lenient。
RAG启用时（valid_source_ids 非空），每条建议的 sources 必须在本轮检索片段内，防止编造来源。
"""

from __future__ import annotations

import json
import re


VALID_CONFIDENCE = {"高", "中", "低"}
VALID_STATUS = {"ok", "insufficient", "out_of_scope"}


class OutputInvalidError(ValueError):
    """模型输出不符合约定格式。"""


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
        text = text.strip()
    return text


def _first_json_object(text: str) -> str | None:
    """尝试从整段或首尾括号截取一个JSON对象，找不到返回None。"""
    candidate = _strip_fences(text)
    try:
        json.loads(candidate)
        return candidate
    except (ValueError, TypeError):
        pass
    start = candidate.find("{")
    if start == -1:
        return None
    depth = 0
    for idx in range(start, len(candidate)):
        if candidate[idx] == "{":
            depth += 1
        elif candidate[idx] == "}":
            depth -= 1
            if depth == 0:
                return candidate[start : idx + 1]
    return None


def _lenient_parse(text: str, max_behaviors: int) -> dict:
    """宽容解析：按 1./2./3. 分条，无法确定字段时整体作为notice。"""
    text = text.strip()
    parts = re.split(r"\n\s*\d+[.、]\s*", text)
    if len(parts) <= 1:
        return {"status": "ok", "notice": text[:200], "items": [], "parse_mode": "lenient"}

    notice = parts[0].strip() or "已给出行为建议（宽容解析）"
    items = []
    for part in parts[1 : max_behaviors + 1]:
        behavior = reason = ""
        for line in part.splitlines():
            m = re.match(r"^\s*(?:行为|behaviour|behavior)\s*[:：]\s*(.+)$", line)
            if m:
                behavior = m.group(1).strip()
                continue
            m = re.match(r"^\s*(?:理由|reason)\s*[:：]\s*(.+)$", line)
            if m:
                reason = m.group(1).strip()
        if not behavior:
            behavior = part.split("。")[0].strip()[:80]
        if not reason:
            reason = part.strip()[:120]
        items.append(
            {
                "behavior": behavior,
                "reason": reason,
                "sources": [],
                "confidence": "中",
            }
        )
    return {"status": "ok", "notice": notice, "items": items, "parse_mode": "lenient"}


def parse_output(text: str, config: dict, valid_source_ids: set[str] | None = None) -> dict:
    """解析并校验模型输出，返回规范化结果；失败抛出 OutputInvalidError。"""
    max_behaviors = int(config["output"].get("max_behaviors", 3))
    confidence_values = set(config["output"].get("confidence_values", VALID_CONFIDENCE))
    strict = bool(config["model"].get("strict_json", True))
    valid_source_ids = valid_source_ids or set()

    if not strict:
        parsed = _lenient_parse(text, max_behaviors)
        parsed.setdefault("confidence_values", sorted(confidence_values))
        return parsed

    object_text = _first_json_object(text)
    if object_text is None:
        raise OutputInvalidError("模型输出不是JSON，无法解析")
    try:
        parsed = json.loads(object_text)
    except ValueError as exc:
        raise OutputInvalidError(f"模型输出JSON解析失败：{exc}") from exc

    if not isinstance(parsed, dict):
        raise OutputInvalidError("模型输出顶层不是JSON对象")

    status = str(parsed.get("status", "ok"))
    if status not in VALID_STATUS:
        raise OutputInvalidError(f"status 非法：{status}")

    notice = str(parsed.get("notice", "")).strip()
    raw_items = parsed.get("items", [])
    if status in ("insufficient", "out_of_scope"):
        return {
            "status": status,
            "notice": notice or ("资料不足" if status == "insufficient" else "超出本工具范围"),
            "items": [],
            "parse_mode": "strict",
        }

    if not isinstance(raw_items, list):
        raise OutputInvalidError("items 不是数组")
    if not raw_items:
        return {"status": "ok", "notice": notice or "未给出具体建议", "items": [], "parse_mode": "strict"}

    items = []
    for raw in raw_items[:max_behaviors]:
        if not isinstance(raw, dict):
            raise OutputInvalidError("items 中存在非对象元素")
        behavior = str(raw.get("behavior", "")).strip()
        reason = str(raw.get("reason", "")).strip()
        if not behavior or not reason:
            raise OutputInvalidError("建议缺少 behavior 或 reason")
        confidence = str(raw.get("confidence", "中")).strip()
        if confidence not in confidence_values:
            confidence = "中"
        sources = raw.get("sources", []) or []
        if not isinstance(sources, list):
            sources = []
        sources = [str(s) for s in sources if str(s).strip()]
        # 程序检查：引用的来源编号必须在本轮实际检索到的片段内，防止模型编造来源。
        for source in sources:
            if source not in valid_source_ids:
                raise OutputInvalidError(f"来源编号 {source} 不在本轮检索片段中（{sorted(valid_source_ids)}）")
        items.append(
            {
                "behavior": behavior,
                "reason": reason,
                "sources": sources,
                "confidence": confidence,
            }
        )
    return {"status": "ok", "notice": notice, "items": items, "parse_mode": "strict"}