"""非AI基线：复用什么都不依赖模型的规则预测，输出统一结构。

作为实验7对比基准的“无AI方法/初版”，与AI原型使用相同输入与判断规则，
便于比较 AI 相对规则模板是否真正带来可观察提升（更贴合角色目标、禁忌与场景）。
"""

from __future__ import annotations

from services.behavior_engine import predict_behaviors


def baseline_predict(data: dict) -> dict:
    """把规则预测规范化成与AI原型一致的字段，方便同表对比。"""
    try:
        result = predict_behaviors(data)
    except ValueError as exc:
        return {
            "status": "invalid_input",
            "notice": str(exc),
            "items": [],
            "method": "rule-baseline",
            "error": None,
        }
    items = [
        {
            "behavior": item.get("behavior", ""),
            "reason": item.get("reason", ""),
            "sources": [],
            "confidence": item.get("confidence", "中"),
        }
        for item in result.get("items", [])
    ]
    return {
        "status": "ok",
        "notice": result.get("notice", ""),
        "items": items,
        "method": "rule-baseline",
        "error": None,
    }