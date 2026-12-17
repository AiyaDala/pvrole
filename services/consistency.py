"""世界观一致性审查：二次调用 + 确定性校验。

设计原则（对应规范）：
- 生成建议后，额外发一次“一致性审查”，只依据本轮注入的 W# 世界条目判断每条建议是否冲突；
- 审查结果必须经过确定性校验：`entry_id` 必须属于本轮注入的世界条目，否则丢弃该冲突，
  绝不把伪造条目当成有效冲突；
- 任何失败（无世界观 / 本地 mock、stub / 模型不可用 / 输出不可解析）都返回
  `checked=False` 并给出可读原因，绝不伪装成“检查通过”。
"""

from __future__ import annotations

import json
import re

from services.model_client import ModelClient

VALID_CONSISTENCY = {"ok", "conflict", "uncertain"}
VALID_SEVERITY = {"高", "中", "低"}


def _first_json_object(text: str) -> str | None:
    candidate = (text or "").strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z]*\s*", "", candidate)
        candidate = re.sub(r"\s*```$", "", candidate).strip()
    try:
        json.loads(candidate)
        return candidate
    except (ValueError, TypeError):
        pass
    start = candidate.find("{")
    if start == -1:
        return None
    depth = 0
    for index in range(start, len(candidate)):
        if candidate[index] == "{":
            depth += 1
        elif candidate[index] == "}":
            depth -= 1
            if depth == 0:
                return candidate[start : index + 1]
    return None


def build_audit_messages(world_items: list[dict], items: list[dict]) -> tuple[str, str]:
    entries = "\n".join(
        f"[{w.get('source_id', '')}] {w.get('title', '')}：{w.get('text', '')}" for w in world_items
    )
    lines = []
    for index, item in enumerate(items, start=1):
        lines.append(f"{index}. 行为：{item.get('behavior', '')}\n   理由：{item.get('reason', '')}")
    system = (
        "你是严格的世界观一致性审查员。只依据给定的世界观条目判断建议是否与设定冲突，"
        "不得臆造条目以外的设定，也不评判建议的好坏。"
    )
    user = (
        "【世界观条目】\n"
        + entries
        + "\n\n【待审查建议】\n"
        + "\n".join(lines)
        + "\n\n【任务】\n逐条判断每条建议是否与任一世界观条目冲突。只输出严格 JSON：\n"
        '{"items":[{"index":1,"consistency":"ok|conflict|uncertain",'
        '"conflicts":[{"entry_id":"W1","severity":"高|中|低","why":"一句话"}]}]}\n'
        "规则：不冲突写 ok 且 conflicts 为空数组；无法判断写 uncertain；"
        "冲突时 entry_id 只能引用上面列出的条目编号，禁止编造。"
    )
    return system, user


def parse_audit(text: str, valid_entry_ids: set[str], max_items: int) -> dict[int, dict]:
    obj_text = _first_json_object(text)
    if obj_text is None:
        raise ValueError("审查输出不是 JSON")
    data = json.loads(obj_text)
    if not isinstance(data, dict):
        raise ValueError("审查输出顶层不是对象")
    result: dict[int, dict] = {}
    for raw in data.get("items") or []:
        if not isinstance(raw, dict):
            continue
        try:
            index = int(raw.get("index"))
        except (TypeError, ValueError):
            continue
        if index < 1 or index > max_items:
            continue
        consistency = str(raw.get("consistency", "uncertain")).strip()
        if consistency not in VALID_CONSISTENCY:
            consistency = "uncertain"
        conflicts = []
        for conflict in raw.get("conflicts") or []:
            if not isinstance(conflict, dict):
                continue
            entry_id = str(conflict.get("entry_id", "")).strip()
            if entry_id not in valid_entry_ids:
                continue  # 丢弃编造/越界的条目编号
            severity = str(conflict.get("severity", "中")).strip()
            if severity not in VALID_SEVERITY:
                severity = "中"
            conflicts.append(
                {"entry_id": entry_id, "severity": severity, "why": str(conflict.get("why", "")).strip()[:200]}
            )
        if consistency == "conflict" and not conflicts:
            consistency = "uncertain"  # 声称冲突却没有合法条目，降级为待核
        if consistency != "conflict":
            conflicts = []
        result[index] = {"consistency": consistency, "conflicts": conflicts}
    return result


def check_world_consistency(config: dict, provider: str, world_items: list[dict], items: list[dict]):
    """返回 (items, checked, notice)。可能给每条 item 增加 consistency / conflicts。"""
    if not items:
        return items, False, "无建议可检查"
    if not world_items:
        return items, False, "无世界观设定，未执行一致性检查"
    setting = (config.get("world") or {}).get("consistency_check") or {}
    if not setting.get("enabled", True):
        return items, False, "一致性检查未开启"
    if provider in ("mock", "stub"):
        return items, False, "本地模式（mock/stub）不执行语义一致性检查"

    try:
        client = ModelClient(config["model"])
        system, user = build_audit_messages(world_items, items)
        raw, _usage = client.complete(system, user, json_mode=True)
        mapping = parse_audit(raw, {w.get("source_id") for w in world_items}, max_items=len(items))
    except Exception as exc:  # noqa: BLE001 - 审查失败不应让主流程失败
        return items, False, f"一致性审查不可用：{exc}"

    for index, item in enumerate(items, start=1):
        info = mapping.get(index)
        if info:
            item["consistency"] = info["consistency"]
            item["conflicts"] = info["conflicts"]
        else:
            item["consistency"] = "uncertain"
            item["conflicts"] = []
    return items, True, ""
