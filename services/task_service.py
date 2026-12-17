"""实验8集成层：AI 任务的生命周期、状态机与降级策略。

一次“生成行为建议”在集成层是一个有编号的任务，而不是一次同步请求：
- 创建任务时后端完成输入校验、角色档案复核与重复提交合并，立即返回任务号；
- 任务在后台线程执行，页面按固定间隔轮询状态，不编造进度百分比；
- 任务状态、结果与状态流转事件写入 SQLite，刷新页面后可恢复；
- 支持取消：排队中直接取消；处理中只能停止界面等待，已发出的模型请求无法中断，
  其迟到结果会被丢弃并记录，不覆盖任务状态；
- 失败时给出明确错误码、可采取的操作，并提供规则建议、缓存结果、人工处理三条降级路径；
- 最终结果（AI原样/AI编辑/人工/规则/缓存）单独保存在 saved_results 表，保留期独立于任务。
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone

from services.ai_config import load_config
from services.ai_pipeline import (
    STATUS_CANCELLED,
    InputInvalidError,
    prepare_request,
    run_ai_prediction,
)
from services.behavior_engine import predict_behaviors
from services.integration_config import load_integration_config
from services.run_logger import RunLogger
from storage.database import CharacterRepository, TaskRepository, WorldRepository, utc_now

logger = logging.getLogger("role_predictor.task")

STATUS_QUEUED = "queued"
STATUS_PROCESSING = "processing"
STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"
STATUS_SAVED = "saved"
STATUS_MANUAL = "manual"
STATUS_ABANDONED = "abandoned"

ACTIVE_STATUSES = (STATUS_QUEUED, STATUS_PROCESSING)
SUCCESS_OUTCOMES = {"ok", "insufficient", "out_of_scope", "no_relevant_context"}
SAVED_ORIGINS = {"ai_as_is", "ai_edited", "manual", "rule", "cache"}
CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# 失败码 -> (提示语, 可采取的操作)。提示语说明“现在处于什么状态、还能做什么”。
FAILURE_MESSAGES = {
    "model_timeout": (
        "AI 服务响应超时，本次任务没有生成可用结果。可以重试，或改用规则建议 / 人工处理。",
        ["retry", "use_rule", "manual", "abandon"],
    ),
    "model_unavailable": (
        "AI 服务暂时不可用或网络中断，本次任务没有生成结果。可以稍后重试，或改用规则建议 / 人工处理。",
        ["retry", "use_rule", "manual", "abandon"],
    ),
    "output_invalid": (
        "AI 返回的内容不符合约定格式，已停止使用该结果，以免把不可靠内容当成建议。可以重试，或改用规则建议 / 人工处理。",
        ["retry", "use_rule", "manual", "abandon"],
    ),
    "invalid_input": (
        "任务输入未通过后端校验，未调用模型。请修改输入后重新发起。",
        ["edit_input"],
    ),
    "prompt_injection": (
        "检测到疑似提示注入指令，已拒绝本次请求，未调用模型。请使用普通场景描述重新输入。",
        ["edit_input", "manual", "abandon"],
    ),
    "server_restarted": (
        "服务重启导致任务中断，未完成的模型结果无法恢复。请重新发起任务。",
        ["retry", "use_rule", "manual"],
    ),
    "internal_error": (
        "处理过程中出现未预期异常，任务已停止。可以重试；如果重复失败，请改用规则建议或人工处理。",
        ["retry", "use_rule", "manual", "abandon"],
    ),
}

OUTCOME_LABELS = {
    "ok": "已生成建议",
    "insufficient": "信息不足，未生成建议",
    "out_of_scope": "超出范围，模型未作答",
    "no_relevant_context": "资料不足，未生成建议",
}


class TaskError(Exception):
    """可返回给前端的业务错误。"""

    def __init__(self, code: str, message: str, http_status: int = 400, actions: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.actions = actions or []


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _request_key(prepared: dict) -> str:
    payload = {
        "character": prepared["character"],
        "scene": prepared["scene"],
        "choices": prepared["choices"],
        "secondary_goals": prepared.get("secondary_goals", ""),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


class TaskManager:
    def __init__(self, project_root, task_repository: TaskRepository, character_repository: CharacterRepository,
                 integration_config: dict | None = None, world_repository: WorldRepository | None = None):
        self.root = project_root
        self.repo = task_repository
        self.characters = character_repository
        self.worlds = world_repository
        self.config = integration_config or load_integration_config(project_root)
        self.task_settings = self.config["task"]
        self.saved_settings = self.config["saved_results"]
        self.demo_settings = self.config["demo"]
        self._create_lock = threading.Lock()
        self._threads: dict[str, threading.Thread] = {}

    # ------------------------------------------------------------------ 元信息

    def meta(self) -> dict:
        return {
            "version": self.config.get("version", ""),
            "simulation_enabled": bool(self.demo_settings.get("allow_simulation")),
            "allowed_simulations": list(self.demo_settings.get("allowed_simulations") or []),
            "poll_interval_ms": self.task_settings["poll_interval_ms"],
            "slow_warning_seconds": self.task_settings["slow_warning_seconds"],
            "max_active_per_client": self.task_settings["max_active_per_client"],
            "dedupe_window_seconds": self.task_settings["dedupe_window_seconds"],
            "task_retention_days": self.task_settings["retention_days"],
            "saved_result_retention_days": self.saved_settings["retention_days"],
            "statuses": {
                STATUS_QUEUED: "排队中",
                STATUS_PROCESSING: "处理中",
                STATUS_SUCCEEDED: "已完成",
                STATUS_FAILED: "失败",
                STATUS_CANCELLED: "已取消",
                STATUS_SAVED: "已保存",
                STATUS_MANUAL: "已转人工",
                STATUS_ABANDONED: "已放弃",
            },
            "outcomes": OUTCOME_LABELS,
        }

    # ------------------------------------------------------------------ 创建

    def create_task(self, client_id, data: dict, *, force_new: bool = False) -> dict:
        client_id = self._require_client(client_id)
        data = data or {}
        ai_config = load_config(self.root)
        character, character_id = self._resolve_character(data)

        try:
            prepared = prepare_request(
                {
                    "character": character,
                    "scene": data.get("scene", ""),
                    "choices": data.get("choices", ""),
                    "secondary_goals": data.get("secondary_goals", data.get("secondaryGoal", "")),
                },
                ai_config,
            )
        except InputInvalidError as exc:
            raise TaskError(exc.code, str(exc), 400, ["edit_input"]) from exc

        world_id = prepared["character"].get("world_id")
        world_entries: list[dict] = []
        world_name = ""
        if world_id not in (None, "", 0, "0") and self.worlds:
            world = self.worlds.get(int(world_id))
            if world:
                world_name = world["name"]
                world_entries = self.worlds.entries_for_world(int(world_id))
        prepared["world_entries"] = world_entries

        simulate = str(data.get("simulate") or "").strip()
        if simulate:
            if not self.demo_settings.get("allow_simulation"):
                raise TaskError(
                    "simulation_disabled",
                    "演示模拟功能已关闭（config/integration.json 的 demo.allow_simulation=false）。",
                    400,
                    ["edit_input"],
                )
            if simulate not in self.demo_settings.get("allowed_simulations", []):
                raise TaskError("simulation_unknown", f"不支持的模拟类型：{simulate}", 400, ["edit_input"])

        request_key = _request_key(prepared)
        force_new = bool(force_new)

        with self._create_lock:
            # 重复提交：同一会话、同一输入的进行中任务直接合并；短时间内的重复点击也合并。
            if not force_new and not simulate:
                active = self.repo.find_active_task(client_id, request_key)
                if active:
                    task = self.get_task(client_id, active["task_id"])
                    task["deduplicated"] = True
                    task["dedupe_reason"] = "active"
                    return {"task": task, "deduplicated": True, "dedupe_reason": "active"}
                since = (datetime.now(timezone.utc) - timedelta(seconds=self.task_settings["dedupe_window_seconds"]))
                recent = self.repo.find_recent_task(client_id, request_key, since.isoformat(timespec="seconds"))
                if recent:
                    task = self.get_task(client_id, recent["task_id"])
                    task["deduplicated"] = True
                    task["dedupe_reason"] = "recent"
                    return {"task": task, "deduplicated": True, "dedupe_reason": "recent"}

            if self.repo.count_active(client_id) >= self.task_settings["max_active_per_client"]:
                raise TaskError(
                    "too_many_active_tasks",
                    f"当前会话还有 {self.task_settings['max_active_per_client']} 个任务在处理中。"
                    "请等待完成或取消其中一个后再发起。",
                    429,
                    ["cancel_task"],
                )
            if self.repo.count_active() >= self.task_settings["max_active_global"]:
                raise TaskError(
                    "server_busy",
                    "服务器当前处理中的任务较多，请稍后重试。",
                    503,
                    ["retry"],
                )

            task_id = secrets.token_hex(8)
            now = utc_now()
            task = {
                "task_id": task_id,
                "client_id": client_id,
                "request_key": request_key,
                "character_id": character_id,
                "character_name": prepared["character"]["name"],
                "scene": prepared["scene"],
                "choices": prepared["choices"],
                "status": STATUS_QUEUED,
                "input": {
                    "character": prepared["character"],
                    "character_id": character_id,
                    "character_name": prepared["character"]["name"],
                    "scene": prepared["scene"],
                    "choices": prepared["choices"],
                    "secondary_goals": prepared.get("secondary_goals", ""),
                    "world_id": world_id,
                    "world_name": world_name,
                },
                "simulate": simulate,
                "provider": ai_config["model"].get("provider", "cloud"),
                "config_version": ai_config.get("version", ""),
                "created_at": now,
                "updated_at": now,
            }
            self.repo.create_task(task)
            thread = threading.Thread(
                target=self._run_task,
                args=(task_id, prepared, simulate),
                name=f"ai-task-{task_id}",
                daemon=True,
            )
            self._threads[task_id] = thread
            thread.start()

        return {"task": self.get_task(client_id, task_id), "deduplicated": False}

    def _resolve_character(self, data: dict):
        character_id = data.get("character_id")
        if character_id not in (None, "", 0, "0"):
            try:
                character_id = int(character_id)
            except (TypeError, ValueError) as exc:
                raise TaskError("invalid_input", "character_id 必须是整数。", 400, ["edit_input"]) from exc
            row = self.characters.get(character_id)
            if not row:
                raise TaskError(
                    "character_not_found",
                    "所选角色档案不存在，可能已被删除。请刷新列表后重新选择角色。",
                    400,
                    ["reload_characters"],
                )
            # 有 character_id 时以后端保存的档案为准，避免前端篡改已保存的角色设定。
            return (
                {
                    "name": row["name"],
                    "identity": row["identity"],
                    "goals": row["goals"],
                    "personality": row["personality"],
                    "capabilities": row["capabilities_text"],
                    "relationships": row["relationships"],
                    "boundaries": row["boundaries_text"],
                    "values": row["values_text"],
                    "forbiddenActions": row["forbidden_actions"],
                    "world_id": row["world_id"],
                },
                character_id,
            )
        character = data.get("character")
        if not isinstance(character, dict):
            raise TaskError("invalid_input", "缺少角色档案：请选择已保存角色或提交 character 字段。", 400, ["edit_input"])
        return character, None

    # ------------------------------------------------------------------ 执行

    def _run_task(self, task_id: str, prepared: dict, simulate: str):
        try:
            if not self.repo.claim_task(task_id):
                self.repo.finish_cancelled(task_id, event_detail="任务在开始执行前已被取消，未调用模型")
                return

            data = dict(prepared)
            if simulate:
                data["_simulate"] = simulate
            result = run_ai_prediction(data, self.root, run_id=task_id)

            current = self.repo.get_task(task_id)
            if not current:
                return
            if current["cancel_requested"]:
                # 用户在模型调用期间取消：迟到结果只记录、不展示、不覆盖任务状态。
                self.repo.finish_cancelled(
                    task_id,
                    late_result=result,
                    event_detail="用户已取消：迟到结果被丢弃并记录，不作为任务结果展示",
                )
                return

            status = str(result.get("status", ""))
            if status == STATUS_CANCELLED:
                self.repo.finish_cancelled(task_id, event_detail="任务已取消，未调用模型")
                return

            if status in SUCCESS_OUTCOMES:
                ok = self.repo.finish_success(
                    task_id,
                    outcome=status,
                    result={
                        "status": status,
                        "notice": result.get("notice", ""),
                        "items": result.get("items", []),
                        "parse_mode": result.get("parse_mode", ""),
                        "consistency_checked": result.get("consistency_checked"),
                        "consistency_notice": result.get("consistency_notice", ""),
                    },
                    retrieved=self._public_sources(result.get("retrieved_chunks")),
                    usage=result.get("usage") or {},
                    provider=str(result.get("provider", "")),
                    config_version=str(result.get("config_version", "")),
                    latency_ms=float(result.get("latency_ms") or 0),
                    event_detail=(
                        f"执行完成：{OUTCOME_LABELS.get(status, status)}"
                        f"（{len(result.get('items') or [])} 条建议）"
                    ),
                )
                if not ok:
                    self.repo.finish_cancelled(
                        task_id,
                        late_result=result,
                        event_detail="用户已取消：结果返回时任务已取消，未采用",
                    )
                return

            code = status if status in FAILURE_MESSAGES else "internal_error"
            message, actions = FAILURE_MESSAGES[code]
            ok = self.repo.finish_failure(
                task_id,
                code=code,
                message=message,
                actions=actions,
                result={
                    "status": status,
                    "notice": result.get("notice", ""),
                    "items": [],
                },
                retrieved=self._public_sources(result.get("retrieved_chunks")),
                usage=result.get("usage") or {},
                provider=str(result.get("provider", "")),
                config_version=str(result.get("config_version", "")),
                latency_ms=float(result.get("latency_ms") or 0),
                event_detail=f"执行失败：{code}（{message}）",
            )
            if not ok:
                self.repo.finish_cancelled(
                    task_id,
                    late_result=result,
                    event_detail="用户已取消：失败结果返回时任务已取消，未采用",
                )
        except Exception as exc:  # noqa: BLE001 - 任务线程必须兜底，避免线程静默死亡
            logger.exception("task %s failed unexpectedly", task_id)
            code = "internal_error"
            message, actions = FAILURE_MESSAGES[code]
            ok = self.repo.finish_failure(
                task_id,
                code=code,
                message=message,
                actions=actions,
                result={"status": "internal_error", "notice": message, "items": []},
                event_detail=f"执行异常：{type(exc).__name__}",
            )
            if not ok:
                self.repo.finish_cancelled(task_id, event_detail="任务异常结束时已被取消，未采用异常结果")
        finally:
            self._threads.pop(task_id, None)

    @staticmethod
    def _public_sources(retrieved) -> list[dict]:
        sources = []
        for item in retrieved or []:
            sources.append(
                {
                    "source_id": item.get("source_id", ""),
                    "source_file": item.get("source_file", ""),
                    "title": item.get("title", ""),
                    "text": item.get("text", ""),
                    "score": item.get("score"),
                    "source_type": item.get("source_type", ""),
                    "category": item.get("category", ""),
                }
            )
        return sources

    # ------------------------------------------------------------------ 查询

    def get_task(self, client_id, task_id: str, *, include_details: bool = True) -> dict:
        task = self._owned(client_id, task_id)
        return self._decorate(task, include_details=include_details)

    def list_tasks(self, client_id, limit: int = 20) -> list[dict]:
        client_id = self._require_client(client_id)
        limit = max(1, min(int(limit or 20), 50))
        return [self._decorate(task, include_details=True) for task in self.repo.list_tasks(client_id, limit)]

    def _decorate(self, task: dict, *, include_details: bool = True) -> dict:
        now = datetime.now(timezone.utc)
        created = _parse_time(task.get("created_at")) or now
        finished = _parse_time(task.get("finished_at"))
        status = task["status"]
        elapsed_ms = int(((finished or now) - created).total_seconds() * 1000)
        result = task.get("result") or {}
        input_data = task.get("input") or {}

        error = None
        if task.get("error_code"):
            error = {
                "code": task["error_code"],
                "message": task.get("error_message") or FAILURE_MESSAGES.get(task["error_code"], ("任务失败。", []))[0],
                "actions": task.get("error_actions") or [],
                "retriable": task["error_code"] in {"model_timeout", "model_unavailable", "output_invalid", "server_restarted", "internal_error"},
            }

        saved = self.repo.find_saved_result_for_task(task["task_id"])
        items = result.get("items") or []
        if saved and status in (STATUS_SAVED, STATUS_MANUAL):
            items = saved.get("items") or []
        dto = {
            "task_id": task["task_id"],
            "client_id": task["client_id"],
            "status": status,
            "outcome": task.get("outcome"),
            "outcome_label": OUTCOME_LABELS.get(task.get("outcome") or "", ""),
            "input": {
                "character_id": input_data.get("character_id", task.get("character_id")),
                "character_name": task.get("character_name", ""),
                "character": input_data.get("character"),
                "scene": task.get("scene", ""),
                "choices": task.get("choices", ""),
                "secondary_goals": input_data.get("secondary_goals", ""),
                "world_id": input_data.get("world_id"),
                "world_name": input_data.get("world_name", ""),
            },
            "request_key": task.get("request_key", ""),
            "provider": task.get("provider", ""),
            "config_version": task.get("config_version", ""),
            "created_at": task.get("created_at"),
            "updated_at": task.get("updated_at"),
            "started_at": task.get("started_at"),
            "finished_at": task.get("finished_at"),
            "saved_at": task.get("saved_at"),
            "elapsed_ms": elapsed_ms,
            "latency_ms": task.get("latency_ms"),
            "cancel_requested": task.get("cancel_requested", False),
            "late_result_ignored": task.get("late_result_ignored", False),
            "notice": result.get("notice") or (error["message"] if error else ""),
            "items": items if status in (STATUS_SUCCEEDED, STATUS_SAVED, STATUS_MANUAL) else [],
            "sources": task.get("retrieved") or [],
            "consistency_checked": result.get("consistency_checked"),
            "consistency_notice": result.get("consistency_notice", ""),
            "usage": task.get("usage") or {},
            "error": error,
            "saved_result": saved,
            "can_cancel": status in ACTIVE_STATUSES and not task.get("cancel_requested"),
            "can_retry": status in (STATUS_FAILED, STATUS_CANCELLED, STATUS_ABANDONED, STATUS_SUCCEEDED),
            "can_regenerate": status in (STATUS_SUCCEEDED, STATUS_SAVED, STATUS_MANUAL),
            "can_edit": status == STATUS_SUCCEEDED and bool(items),
            "can_save": status == STATUS_SUCCEEDED and bool(items),
            "can_abandon": status in (STATUS_SUCCEEDED, STATUS_FAILED, STATUS_CANCELLED),
            "can_delete": status not in ACTIVE_STATUSES,
            "deduplicated": False,
        }
        if status in ACTIVE_STATUSES:
            dto["waiting"] = {
                "elapsed_ms": elapsed_ms,
                "slow": elapsed_ms > self.task_settings["slow_warning_seconds"] * 1000,
                "slow_warning_seconds": self.task_settings["slow_warning_seconds"],
                "hint": "AI 服务未提供可核验的处理进度，完成前只显示已等待时间，不显示百分比。",
            }
        if include_details:
            dto["events"] = self.repo.list_events(task["task_id"])
            dto["fallbacks"] = self._fallbacks(task, status)
        return dto

    def _fallbacks(self, task: dict, status: str) -> dict:
        fallbacks = {"rule_available": True, "manual_available": True, "cached": None}
        if status in (STATUS_FAILED, STATUS_CANCELLED, STATUS_SUCCEEDED):
            cached = self.repo.find_cached_success(task["client_id"], task["request_key"], task["task_id"])
            if cached:
                cached_result = cached.get("result") or {}
                # 如果缓存任务已被用户编辑保存，优先采用用户确认过的版本。
                cached_saved = self.repo.find_saved_result_for_task(cached["task_id"])
                cached_items = (cached_saved or {}).get("items") or cached_result.get("items") or []
                if cached_items:
                    fallbacks["cached"] = {
                        "task_id": cached["task_id"],
                        "created_at": cached.get("created_at"),
                        "notice": cached_result.get("notice", ""),
                        "items": cached_items,
                        "sources": cached.get("retrieved") or [],
                    }
        return fallbacks

    def _owned(self, client_id, task_id: str) -> dict:
        client_id = self._require_client(client_id)
        task = self.repo.get_task(str(task_id))
        if not task or task["client_id"] != client_id:
            # 不区分“不存在”和“不属于本会话”，避免泄露其他会话的任务编号。
            raise TaskError("task_not_found", "任务不存在或不属于当前会话。", 404, ["list_tasks"])
        return task

    @staticmethod
    def _require_client(client_id) -> str:
        value = str(client_id or "").strip()
        if not CLIENT_ID_PATTERN.match(value):
            raise TaskError(
                "invalid_client",
                "缺少或无效的会话标识（client_id）：请刷新页面后重试。",
                400,
                ["reload_page"],
            )
        return value

    # ------------------------------------------------------------------ 取消

    def cancel_task(self, client_id, task_id: str) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] not in ACTIVE_STATUSES:
            raise TaskError("task_not_cancellable", "任务已结束，无法取消。", 409, ["view_task"])

        updated = self.repo.request_cancel(task["task_id"]) or task
        if updated["status"] == STATUS_CANCELLED:
            return {
                "task": self.get_task(client_id, task_id),
                "cancel_scope": "queued",
                "message": "任务尚未开始，已直接取消，不会再调用模型。",
            }
        if updated["status"] not in ACTIVE_STATUSES:
            raise TaskError("task_not_cancellable", "任务刚刚已结束，无法取消。", 409, ["view_task"])

        return {
            "task": self.get_task(client_id, task_id),
            "cancel_scope": "processing",
            "message": "已停止界面等待。已发出的模型请求无法中断，其迟到结果会被丢弃并记录，不会覆盖任务状态。",
        }

    # ------------------------------------------------------------------ 保存与降级

    def save_result(self, client_id, task_id: str, data: dict) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] != STATUS_SUCCEEDED:
            raise TaskError("task_not_editable", "只有已完成且未保存的任务可以保存结果。", 409, ["view_task"])
        mode = str((data or {}).get("mode") or "edited")
        if mode not in ("as_is", "edited"):
            raise TaskError("invalid_mode", "保存方式只能是 as_is 或 edited。", 400, ["edit_result"])

        allowed_sources = {item.get("source_id") for item in (task.get("retrieved") or [])}
        if mode == "as_is":
            items = (task.get("result") or {}).get("items") or []
            if not items:
                raise TaskError("empty_result", "本次任务没有可保存的 AI 建议，请改用人工处理。", 400, ["manual"])
        else:
            items = self._validate_items((data or {}).get("items"), allowed_sources)

        note = str((data or {}).get("note") or "").strip()[:500]
        origin = "ai_as_is" if mode == "as_is" else "ai_edited"
        saved = self.repo.create_saved_result(
            task_id=task["task_id"],
            client_id=task["client_id"],
            origin=origin,
            items=items,
            note=note,
            character_name=task["character_name"],
            scene=task["scene"],
            consistency_checked=bool((task.get("result") or {}).get("consistency_checked")),
            consistency_notice=str((task.get("result") or {}).get("consistency_notice") or ""),
        )
        if not self.repo.mark_saved(
            task["task_id"], detail=f"用户已保存结果（{origin}，{len(items)} 条）"
        ):
            self.repo.delete_saved_result(saved["id"], task["client_id"])
            raise TaskError("task_not_editable", "任务状态已变化，保存未生效，请刷新后重试。", 409, ["view_task"])
        return {"task": self.get_task(client_id, task_id), "saved_result": saved}

    def submit_manual(self, client_id, task_id: str, data: dict) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] not in (STATUS_FAILED, STATUS_SUCCEEDED, STATUS_CANCELLED):
            raise TaskError("task_not_editable", "当前任务状态不支持转为人工处理。", 409, ["view_task"])
        allowed_sources = {item.get("source_id") for item in (task.get("retrieved") or [])}
        items = self._validate_items((data or {}).get("items"), allowed_sources)
        note = str((data or {}).get("note") or "").strip()[:500]

        saved = self.repo.create_saved_result(
            task_id=task["task_id"],
            client_id=task["client_id"],
            origin="manual",
            items=items,
            note=note,
            character_name=task["character_name"],
            scene=task["scene"],
            consistency_checked=False,
            consistency_notice="人工处理（未做一致性检查）",
        )
        if not self.repo.mark_manual(
            task["task_id"], detail=f"已转人工处理并保存（{len(items)} 条）"
        ):
            self.repo.delete_saved_result(saved["id"], task["client_id"])
            raise TaskError("task_not_editable", "任务状态已变化，人工结果未保存，请刷新后重试。", 409, ["view_task"])
        return {"task": self.get_task(client_id, task_id), "saved_result": saved}

    def adopt_rule(self, client_id, task_id: str) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] not in (STATUS_FAILED, STATUS_SUCCEEDED, STATUS_CANCELLED):
            raise TaskError("task_not_editable", "当前任务状态不支持改用规则建议。", 409, ["view_task"])
        input_data = task.get("input") or {}
        try:
            rule_result = predict_behaviors(
                {
                    "character": input_data.get("character") or {},
                    "scene": task["scene"],
                    "choices": task["choices"],
                }
            )
        except ValueError as exc:
            raise TaskError("rule_failed", f"规则建议生成失败：{exc}", 400, ["manual"]) from exc
        items = self._validate_items(rule_result.get("items"), allowed_sources=set())
        saved = self.repo.create_saved_result(
            task_id=task["task_id"],
            client_id=task["client_id"],
            origin="rule",
            items=items,
            note="采用规则建议（非 AI 基线），由用户确认",
            character_name=task["character_name"],
            scene=task["scene"],
            consistency_checked=False,
            consistency_notice="规则建议（非 AI），未做一致性检查",
        )
        if not self.repo.mark_manual(
            task["task_id"], detail="用户改用规则建议（非 AI 基线）并保存"
        ):
            self.repo.delete_saved_result(saved["id"], task["client_id"])
            raise TaskError("task_not_editable", "任务状态已变化，规则建议未保存，请刷新后重试。", 409, ["view_task"])
        return {"task": self.get_task(client_id, task_id), "saved_result": saved}

    def adopt_cache(self, client_id, task_id: str, data: dict) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] not in (STATUS_FAILED, STATUS_SUCCEEDED, STATUS_CANCELLED):
            raise TaskError("task_not_editable", "当前任务状态不支持采用缓存结果。", 409, ["view_task"])
        source_task_id = str((data or {}).get("source_task_id") or "").strip()
        if not source_task_id:
            raise TaskError("invalid_source_task", "缺少 source_task_id。", 400, ["edit_input"])
        source = self._owned(client_id, source_task_id)
        if source["task_id"] == task["task_id"]:
            raise TaskError("invalid_source_task", "不能把任务自身当作缓存来源。", 400, ["edit_input"])
        if source.get("request_key") != task.get("request_key"):
            raise TaskError(
                "invalid_source_task",
                "缓存任务的输入与当前任务不同，不能直接采用。请重新生成或人工处理。",
                400,
                ["manual"],
            )
        source_result = source.get("result") or {}
        source_saved = self.repo.find_saved_result_for_task(source_task_id)
        items = (source_saved or {}).get("items") or source_result.get("items") or []
        if not items:
            raise TaskError("invalid_source_task", "所选缓存任务没有可用的建议。", 400, ["manual"])
        allowed_sources = {item.get("source_id") for item in (source.get("retrieved") or [])}
        items = self._validate_items(items, allowed_sources)

        saved = self.repo.create_saved_result(
            task_id=task["task_id"],
            client_id=task["client_id"],
            origin="cache",
            items=items,
            note=f"采用任务 {source_task_id} 的缓存结果（生成于 {source.get('created_at')}），可能已过期",
            character_name=task["character_name"],
            scene=task["scene"],
            consistency_checked=bool(source_result.get("consistency_checked")),
            consistency_notice=str(source_result.get("consistency_notice") or ""),
        )
        if not self.repo.mark_manual(
            task["task_id"],
            detail=f"用户采用任务 {source_task_id} 的缓存结果并保存",
        ):
            self.repo.delete_saved_result(saved["id"], task["client_id"])
            raise TaskError("task_not_editable", "任务状态已变化，缓存结果未保存，请刷新后重试。", 409, ["view_task"])
        return {"task": self.get_task(client_id, task_id), "saved_result": saved}

    def abandon_task(self, client_id, task_id: str) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] not in (STATUS_SUCCEEDED, STATUS_FAILED, STATUS_CANCELLED):
            raise TaskError("task_not_abandonable", "当前任务状态不支持放弃结果。", 409, ["view_task"])
        if not self.repo.mark_abandoned(task["task_id"]):
            raise TaskError("task_not_abandonable", "任务状态已变化，放弃未生效，请刷新后重试。", 409, ["view_task"])
        return {"task": self.get_task(client_id, task_id)}

    def delete_task(self, client_id, task_id: str) -> dict:
        task = self._owned(client_id, task_id)
        if task["status"] in ACTIVE_STATUSES:
            raise TaskError("task_still_active", "任务仍在处理中，请先取消后再删除。", 409, ["cancel_task"])
        self.repo.delete_task(task["task_id"])
        return {"deleted": True, "task_id": task["task_id"]}

    # ------------------------------------------------------------------ 已保存结果

    def list_saved_results(self, client_id, limit: int = 50) -> list[dict]:
        client_id = self._require_client(client_id)
        return self.repo.list_saved_results(client_id, max(1, min(int(limit or 50), 100)))

    def delete_saved_result(self, client_id, result_id) -> dict:
        client_id = self._require_client(client_id)
        try:
            result_id = int(result_id)
        except (TypeError, ValueError) as exc:
            raise TaskError("invalid_result_id", "结果编号无效。", 400, []) from exc
        saved = self.repo.get_saved_result(result_id)
        if not saved or saved["client_id"] != client_id:
            raise TaskError("result_not_found", "保存结果不存在或不属于当前会话。", 404, [])
        task = self.repo.get_task(saved["task_id"])
        if task and task["client_id"] == client_id and task["status"] not in ACTIVE_STATUSES:
            # 保存结果与所属任务是同一份用户数据：删除归档时一并移除任务记录，
            # 避免出现“任务显示已保存、归档却不存在”的不一致状态。
            self.repo.delete_task(task["task_id"])
        else:
            self.repo.delete_saved_result(result_id, client_id)
        return {"deleted": True, "result_id": result_id, "task_id": saved["task_id"]}

    # ------------------------------------------------------------------ 维护

    def recover_interrupted(self) -> int:
        task_ids = self.repo.mark_interrupted()
        if task_ids:
            logger.warning("recovered %s interrupted task(s): %s", len(task_ids), ",".join(task_ids))
        return len(task_ids)

    def cleanup(self) -> dict:
        now = datetime.now(timezone.utc)
        task_days = self.task_settings["retention_days"]
        saved_days = self.saved_settings["retention_days"]
        removed_tasks = 0
        removed_results = 0
        removed_run_logs = 0
        if task_days > 0:
            cutoff = (now - timedelta(days=task_days)).isoformat(timespec="seconds")
            removed_tasks = self.repo.cleanup_tasks(cutoff)
            removed_run_logs = RunLogger(self.root).cleanup(task_days)
        if saved_days > 0:
            cutoff = (now - timedelta(days=saved_days)).isoformat(timespec="seconds")
            removed_results = self.repo.cleanup_saved_results(cutoff)
        return {
            "removed_tasks": removed_tasks,
            "removed_saved_results": removed_results,
            "removed_run_logs": removed_run_logs,
        }

    # ------------------------------------------------------------------ 校验

    def _validate_items(self, items, allowed_sources: set) -> list[dict]:
        if not isinstance(items, list) or not items:
            raise TaskError("invalid_items", "请至少保留一条结果（行为与理由都要填写）。", 400, ["edit_result"])
        max_items = self.saved_settings["max_items"]
        if len(items) > max_items:
            raise TaskError("invalid_items", f"最多保存 {max_items} 条结果。", 400, ["edit_result"])

        cleaned = []
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                raise TaskError("invalid_items", f"第 {index} 条结果格式不正确。", 400, ["edit_result"])
            behavior = str(item.get("behavior") or "").strip()
            reason = str(item.get("reason") or "").strip()
            if not behavior or not reason:
                raise TaskError("invalid_items", f"第 {index} 条缺少行为或理由。", 400, ["edit_result"])
            if len(behavior) > 120:
                raise TaskError("invalid_items", f"第 {index} 条行为描述超过 120 字，请精简。", 400, ["edit_result"])
            if len(reason) > 600:
                raise TaskError("invalid_items", f"第 {index} 条理由超过 600 字，请精简。", 400, ["edit_result"])
            confidence = str(item.get("confidence") or "中").strip()
            if confidence not in ("高", "中", "低"):
                raise TaskError("invalid_items", f"第 {index} 条置信度只能是 高/中/低。", 400, ["edit_result"])
            sources = [str(source).strip() for source in (item.get("sources") or []) if str(source).strip()]
            unknown = [source for source in sources if source not in allowed_sources]
            if unknown:
                raise TaskError(
                    "invalid_source",
                    f"第 {index} 条引用了本轮没有检索到的来源：{'、'.join(unknown)}，请只勾选页面上列出的来源。",
                    400,
                    ["edit_result"],
                )
            consistency = str(item.get("consistency") or "").strip()
            conflicts = []
            if consistency == "conflict":
                for conflict in item.get("conflicts") or []:
                    if not isinstance(conflict, dict):
                        continue
                    entry_id = str(conflict.get("entry_id") or "").strip()
                    if entry_id not in allowed_sources:
                        continue
                    severity = str(conflict.get("severity") or "中").strip()
                    if severity not in ("高", "中", "低"):
                        severity = "中"
                    conflicts.append(
                        {
                            "entry_id": entry_id,
                            "severity": severity,
                            "why": str(conflict.get("why") or "").strip()[:200],
                        }
                    )
                if not conflicts:
                    consistency = "uncertain"
            elif consistency not in ("ok", "uncertain"):
                consistency = ""
            cleaned_item = {
                "behavior": behavior,
                "reason": reason,
                "confidence": confidence,
                "sources": sources,
            }
            if consistency:
                cleaned_item["consistency"] = consistency
                cleaned_item["conflicts"] = conflicts if consistency == "conflict" else []
            cleaned.append(cleaned_item)
        return cleaned
