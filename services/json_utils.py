"""共享 JSON 提取工具：从模型输出中截取首个 JSON 对象。

统一 `output_parser` 与 `consistency` 的解析逻辑，避免两份重复实现漂移。
"""

from __future__ import annotations

import json
import re


def strip_fences(text: str) -> str:
    """去掉 ```代码块``` 围栏，返回纯文本。"""
    value = (text or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```[a-zA-Z]*\s*", "", value)
        value = re.sub(r"\s*```$", "", value).strip()
    return value


def first_json_object(text: str) -> str | None:
    """尝试从整段或首尾括号截取一个 JSON 对象，找不到返回 None。"""
    candidate = strip_fences(text)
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
