"""共享文本工具：中文二元组(bigram)分词。

统一 `rag_service` 的检索分词与 `world_book` 的关键词打分，避免两份重复实现漂移。
"""

from __future__ import annotations

import re

_WORD = re.compile(r"[a-z0-9_]+")
_HAN = re.compile(r"[\u4e00-\u9fff]")


def bigrams(text: str) -> set[str]:
    """中文按二元组、英文/数字按整词切分，返回去重集合。"""
    value = (text or "").lower()
    tokens = [match.group() for match in _WORD.finditer(value)]
    han = _HAN.findall(value)
    tokens.extend(han[i] + han[i + 1] for i in range(len(han) - 1))
    return set(tokens)
