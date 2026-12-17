"""角色档案归一化：兼容页面/数据库/旧任务快照里的多种键名。

`ai_pipeline` 与 `rag_service` 共用这一份，避免各自维护导致字段不一致。
"""

from __future__ import annotations


def normalize_character(data: dict) -> dict:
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
