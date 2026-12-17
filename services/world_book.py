"""世界观条目 -> 检索片段，并按“常驻 + 关键词触发”选择注入的子集。

设计要点（对应 docs/角色档案与世界观规范-v1.md）：
- 世界只是容器；条目才是注入的最小单位；
- 常驻条目（always_on）按 priority 排序后无条件注入，受数量与合计字数限制；
- 非常驻条目只有在 keywords 命中“场景+候选选择”时才召回；
- 世界条目引用号用 W1..Wn，与知识库的 S1..Sn 独立编号。
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9_]+")
_HAN = re.compile(r"[\u4e00-\u9fff]")


def _bigrams(text: str) -> set[str]:
    value = (text or "").lower()
    tokens = [m.group() for m in _WORD.finditer(value)]
    han = _HAN.findall(value)
    tokens.extend(han[i] + han[i + 1] for i in range(len(han) - 1))
    return set(tokens)


def _split_keywords(keywords: str) -> list[str]:
    return [kw.strip() for kw in str(keywords or "").replace("，", ",").split(",") if kw.strip()]


def _keyword_hit(query: str, keywords: str) -> int:
    q = (query or "").lower()
    return sum(1 for kw in _split_keywords(keywords) if kw.lower() in q)


def entry_to_chunk(entry: dict, index: int) -> dict:
    return {
        "source_id": f"W{index}",
        "source_file": f"world:{entry.get('world_name') or entry.get('world_id') or ''}",
        "title": entry.get("title", ""),
        "text": entry.get("content", ""),
        "source_type": "world",
        "category": entry.get("category", ""),
        "keywords": entry.get("keywords", ""),
        "always_on": bool(entry.get("always_on")),
        "priority": int(entry.get("priority") or 0),
    }


def select_world_chunks(
    entries: list[dict],
    query: str,
    *,
    always_on_max_count: int = 5,
    always_on_max_chars: int = 1500,
    top_k: int = 3,
) -> list[dict]:
    """从世界条目里挑出本轮要注入的片段（常驻在前，触发在后）。"""
    if not entries:
        return []

    always = sorted(
        [e for e in entries if e.get("always_on")],
        key=lambda e: (-int(e.get("priority") or 0), int(e.get("id") or 0)),
    )
    chosen: list[dict] = []
    total_chars = 0
    for entry in always:
        if len(chosen) >= always_on_max_count:
            break
        length = len(entry.get("content") or "")
        if total_chars + length > always_on_max_chars:
            continue
        chosen.append(entry)
        total_chars += length

    scored: list[tuple[int, dict]] = []
    query_tokens = _bigrams(query)
    for entry in entries:
        if entry.get("always_on"):
            continue
        kw_hits = _keyword_hit(query, entry.get("keywords"))
        if kw_hits <= 0:
            continue
        title_hits = len(query_tokens & _bigrams(entry.get("title", "")))
        scored.append((kw_hits + title_hits, entry))
    scored.sort(key=lambda pair: (-pair[0], int(pair[1].get("id") or 0)))
    chosen.extend(entry for _, entry in scored[: max(0, int(top_k))])

    return [entry_to_chunk(entry, index + 1) for index, entry in enumerate(chosen)]
