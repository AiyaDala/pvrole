"""请求输入公共校验与字段截断，供任务链路与 RAG 入口复用。"""

from __future__ import annotations

TRIM_FIELDS = (
    ("goals", "goals_max_chars"),
    ("personality", "personality_max_chars"),
    ("boundaries", "boundaries_max_chars"),
    ("capabilities", "capabilities_max_chars"),
    ("relationships", "relationships_max_chars"),
    ("identity", "identity_max_chars"),
    ("name", "name_max_chars"),
)


def validate_input(scene: str, choices: str, secondary_goals: str, character: dict,
                   limits: dict) -> tuple[str, str] | None:
    """返回 (error_code, message)，通过则返回 None。

    error_code 为 ``invalid_input`` 或 ``insufficient``，由调用方映射成各自的错误结构。
    """
    if not scene:
        return ("invalid_input", "请输入当前场景或角色面临的问题")
    if len(scene) > int(limits.get("scene_max_chars", 1000)):
        return ("invalid_input", f"场景过长：最多 {limits['scene_max_chars']} 字")
    if len(choices) > int(limits.get("choices_max_chars", 500)):
        return ("invalid_input", f"候选选择过长：最多 {limits['choices_max_chars']} 字")
    if len(secondary_goals) > int(limits.get("secondary_goals_max_chars", 200)):
        return ("invalid_input", f"次要目标过长：最多 {limits['secondary_goals_max_chars']} 字")
    for key, limit_key in TRIM_FIELDS:
        if limit_key in limits and character.get(key) and len(character[key]) > int(limits[limit_key]):
            character[key] = character[key][: int(limits[limit_key])]
    if not character.get("personality"):
        return ("insufficient", "信息不足：缺少性格特征，请补充后再预测。")
    if not character.get("goals") and not secondary_goals:
        return ("insufficient", "信息不足：请至少补充主要目标或次要目标之一，以便推演行为。")
    return None
