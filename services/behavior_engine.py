def predict_behaviors(data):
    character = data.get("character") or {}
    scene = str(data.get("scene", "")).strip()
    choices = str(data.get("choices", "")).strip()

    name = str(character.get("name", "该角色")).strip() or "该角色"
    goals = str(character.get("goals", "")).strip()
    personality = str(character.get("personality", "")).strip()
    values = str(character.get("values", "")).strip()
    forbidden = str(character.get("forbiddenActions", "")).strip()

    if not scene:
        raise ValueError("请输入当前场景或角色面临的问题")

    context_hint = "，".join(part for part in [goals, personality, values] if part)
    candidates = [
        {
            "behavior": f"{name}会先观察局势，再选择风险较低的行动",
            "reason": f"当前人设线索为“{context_hint or '信息不足'}”，先获取信息有助于避免冲动决策。",
            "confidence": "中",
        },
        {
            "behavior": f"{name}会围绕自己的核心目标推进，但保留谈判或调整空间",
            "reason": f"场景描述为“{scene}”。在目标明确的情况下，持续推进目标比立即放弃更符合常见角色动机。",
            "confidence": "中",
        },
    ]
    if choices:
        candidates.append(
            {
                "behavior": f"{name}会比较候选选择后再做决定",
                "reason": f"候选选择为“{choices}”，需要权衡目标、关系和潜在代价。",
                "confidence": "中",
            }
        )
    if forbidden:
        candidates[0]["reason"] += f" 需要避开已记录的禁忌行为：{forbidden}。"

    return {
        "notice": "这是基础规则版建议，不代表确定预测；复杂或冲突场景请人工确认。",
        "items": candidates[:3],
    }
