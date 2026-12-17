"""SQLite 数据访问层。

包含四类数据：
- characters：角色档案（实验4的基础业务数据）；
- ai_tasks：AI 任务主表，保存输入、状态、结果、错误与时间戳，用于刷新恢复与并发隔离；
- ai_task_events：任务状态流转记录（谁在什么时候把任务推进到哪个状态）；
- saved_results：用户最终确认（原样/编辑/人工/规则/缓存）的结果，独立于任务保留期。

连接按操作短开短关，并启用 WAL 与 busy_timeout，允许 HTTP 线程和任务线程并发读写。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    identity TEXT NOT NULL,
    goals TEXT NOT NULL,
    personality TEXT NOT NULL,
    relationships TEXT NOT NULL,
    values_text TEXT NOT NULL,
    forbidden_actions TEXT NOT NULL,
    capabilities_text TEXT NOT NULL DEFAULT '',
    boundaries_text TEXT NOT NULL DEFAULT '',
    world_id INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_tasks (
    task_id TEXT PRIMARY KEY,
    client_id TEXT NOT NULL,
    request_key TEXT NOT NULL,
    character_id INTEGER,
    character_name TEXT NOT NULL,
    scene TEXT NOT NULL,
    choices TEXT NOT NULL,
    status TEXT NOT NULL,
    outcome TEXT,
    error_code TEXT,
    error_message TEXT,
    error_actions_json TEXT,
    input_json TEXT NOT NULL,
    result_json TEXT,
    retrieved_json TEXT,
    usage_json TEXT,
    late_result_json TEXT,
    provider TEXT,
    config_version TEXT,
    latency_ms REAL,
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    late_result_ignored INTEGER NOT NULL DEFAULT 0,
    simulate TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    saved_at TEXT,
    abandoned_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_ai_tasks_client_created ON ai_tasks(client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_ai_tasks_status ON ai_tasks(status);
CREATE INDEX IF NOT EXISTS idx_ai_tasks_request ON ai_tasks(client_id, request_key, created_at DESC);

CREATE TABLE IF NOT EXISTS ai_task_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    state TEXT NOT NULL,
    detail TEXT,
    at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ai_task_events_task ON ai_task_events(task_id, seq);

CREATE TABLE IF NOT EXISTS saved_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id TEXT NOT NULL,
    client_id TEXT NOT NULL,
    origin TEXT NOT NULL,
    items_json TEXT NOT NULL,
    note TEXT,
    character_name TEXT,
    scene TEXT,
    consistency_checked INTEGER NOT NULL DEFAULT 0,
    consistency_notice TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_saved_results_client ON saved_results(client_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_saved_results_task ON saved_results(task_id);

CREATE TABLE IF NOT EXISTS worlds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS world_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    world_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    keywords TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '其他',
    content TEXT NOT NULL,
    always_on INTEGER NOT NULL DEFAULT 0,
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_world_entries_world ON world_entries(world_id);
"""

ACTIVE_STATUSES = ("queued", "processing")
TERMINAL_STATUSES = ("succeeded", "failed", "cancelled", "saved", "manual", "abandoned")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(db_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(Path(db_path), timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA busy_timeout=5000")
    return connection


@contextmanager
def _session(db_path: Path):
    connection = _connect(db_path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _ensure_character_columns(connection: sqlite3.Connection):
    """兼容旧库：为 characters 补充新增列，并把旧的 values/forbidden 合并进 boundaries。"""
    existing = {row["name"] for row in connection.execute("PRAGMA table_info(characters)").fetchall()}
    additions = {
        "capabilities_text": "TEXT NOT NULL DEFAULT ''",
        "boundaries_text": "TEXT NOT NULL DEFAULT ''",
        "background_text": "TEXT NOT NULL DEFAULT ''",
        "world_id": "INTEGER",
    }
    for column, decl in additions.items():
        if column not in existing:
            connection.execute(f"ALTER TABLE characters ADD COLUMN {column} {decl}")
    connection.execute(
        """
        UPDATE characters
        SET boundaries_text = TRIM(
            COALESCE(values_text, '') ||
            CASE WHEN COALESCE(forbidden_actions, '') <> '' THEN '；' || forbidden_actions ELSE '' END
        )
        WHERE COALESCE(boundaries_text, '') = ''
          AND (COALESCE(values_text, '') <> '' OR COALESCE(forbidden_actions, '') <> '')
        """
    )


def init_db(db_path: Path):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with _session(db_path) as connection:
        connection.executescript(SCHEMA)
        _ensure_character_columns(connection)
        _ensure_saved_result_columns(connection)


def _ensure_saved_result_columns(connection: sqlite3.Connection):
    """兼容旧库：为 saved_results 补充一致性归档列。"""
    existing = {row["name"] for row in connection.execute("PRAGMA table_info(saved_results)").fetchall()}
    additions = {
        "consistency_checked": "INTEGER NOT NULL DEFAULT 0",
        "consistency_notice": "TEXT NOT NULL DEFAULT ''",
    }
    for column, decl in additions.items():
        if column not in existing:
            connection.execute(f"ALTER TABLE saved_results ADD COLUMN {column} {decl}")


def _dump(value) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


def _load(value):
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


class CharacterRepository:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        init_db(self.db_path)

    def create(self, data):
        values_raw = str(data.get("values", data.get("values_text", ""))).strip()
        forbidden_raw = str(data.get("forbiddenActions", data.get("forbidden_actions", ""))).strip()
        boundaries = str(data.get("boundaries", data.get("boundaries_text", ""))).strip()
        if not boundaries:
            boundaries = "；".join(part for part in (values_raw, forbidden_raw) if part)
        world_id = data.get("world_id")
        try:
            world_id = int(world_id) if world_id not in (None, "", 0, "0") else None
        except (TypeError, ValueError):
            world_id = None
        fields = {
            "name": str(data.get("name", "")).strip(),
            "identity": str(data.get("identity", "")).strip(),
            "goals": str(data.get("goals", "")).strip(),
            "personality": str(data.get("personality", "")).strip(),
            "relationships": str(data.get("relationships", "")).strip(),
            "capabilities_text": str(data.get("capabilities", data.get("capabilities_text", ""))).strip(),
            "boundaries_text": boundaries,
            "background_text": str(data.get("background", data.get("background_text", ""))).strip(),
            "values_text": values_raw,
            "forbidden_actions": forbidden_raw,
            "world_id": world_id,
        }
        required = {
            "name": "角色名称",
            "identity": "角色身份",
            "personality": "性格特征",
        }
        missing = [label for key, label in required.items() if not fields[key]]
        if missing:
            raise ValueError("请至少填写：" + "、".join(missing))

        created_at = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO characters
                (name, identity, goals, personality, relationships,
                 values_text, forbidden_actions, capabilities_text, boundaries_text, background_text, world_id, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fields["name"],
                    fields["identity"],
                    fields["goals"],
                    fields["personality"],
                    fields["relationships"],
                    fields["values_text"],
                    fields["forbidden_actions"],
                    fields["capabilities_text"],
                    fields["boundaries_text"],
                    fields["background_text"],
                    fields["world_id"],
                    created_at,
                ),
            )
            character_id = cursor.lastrowid
            row = connection.execute("SELECT * FROM characters WHERE id = ?", (character_id,)).fetchone()
        return dict(row) if row else {"id": character_id, **fields, "created_at": created_at}

    def get(self, character_id: int):
        with _session(self.db_path) as connection:
            row = connection.execute("SELECT * FROM characters WHERE id = ?", (int(character_id),)).fetchone()
        return dict(row) if row else None

    def list_all(self):
        with _session(self.db_path) as connection:
            rows = connection.execute("SELECT * FROM characters ORDER BY id DESC").fetchall()
        return [dict(row) for row in rows]


WORLD_ENTRY_CATEGORIES = ("地理", "势力", "规则", "历史", "物品", "称谓", "其他")


class WorldRepository:
    """世界观与条目：一个世界对应多个条目（一对多）。"""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        init_db(self.db_path)

    # ---------- 世界 ----------
    def create(self, data):
        name = str(data.get("name", "")).strip()
        if not name or len(name) > 50:
            raise ValueError("请填写世界名称（≤50字）")
        description = str(data.get("description", "")).strip()[:500]
        created_at = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                "INSERT INTO worlds (name, description, created_at) VALUES (?, ?, ?)",
                (name, description, created_at),
            )
            world_id = cursor.lastrowid
        return self.get(world_id)

    def get(self, world_id):
        with _session(self.db_path) as connection:
            row = connection.execute("SELECT * FROM worlds WHERE id = ?", (int(world_id),)).fetchone()
        return dict(row) if row else None

    def list_all(self):
        with _session(self.db_path) as connection:
            rows = connection.execute("SELECT * FROM worlds ORDER BY id DESC").fetchall()
            counts = {
                row["world_id"]: row["n"]
                for row in connection.execute(
                    "SELECT world_id, COUNT(*) AS n FROM world_entries GROUP BY world_id"
                ).fetchall()
            }
        items = []
        for row in rows:
            data = dict(row)
            data["entry_count"] = int(counts.get(data["id"], 0))
            items.append(data)
        return items

    def delete(self, world_id):
        with _session(self.db_path) as connection:
            connection.execute("DELETE FROM world_entries WHERE world_id = ?", (int(world_id),))
            cursor = connection.execute("DELETE FROM worlds WHERE id = ?", (int(world_id),))
            return cursor.rowcount == 1

    # ---------- 条目 ----------
    def _validate_entry(self, data, world_id, entry_id=None):
        title = str(data.get("title", "")).strip()
        content = str(data.get("content", "")).strip()
        keywords = str(data.get("keywords", "")).strip()
        category = str(data.get("category", "其他")).strip() or "其他"
        always_on = 1 if data.get("always_on") in (1, "1", True, "true", "on", "是") else 0
        try:
            priority = int(data.get("priority", 0) or 0)
        except (TypeError, ValueError):
            priority = 0
        if not title or len(title) > 40:
            raise ValueError("请填写条目标题（≤40字）")
        if not content or len(content) > 300:
            raise ValueError("请填写条目内容（≤300字）")
        if len(keywords) > 100:
            raise ValueError("关键词最多 100 字")
        if not always_on and not keywords:
            raise ValueError("非常驻条目至少需要 1 个关键词")
        if category not in WORLD_ENTRY_CATEGORIES:
            category = "其他"
        if always_on:
            with _session(self.db_path) as connection:
                rows = connection.execute(
                    "SELECT id, content FROM world_entries WHERE world_id = ? AND always_on = 1",
                    (int(world_id),),
                ).fetchall()
            others = [row for row in rows if entry_id is None or int(row["id"]) != int(entry_id)]
            if len(others) + 1 > 5:
                raise ValueError("常驻条目最多 5 条")
            total = sum(len(row["content"] or "") for row in others) + len(content)
            if total > 1500:
                raise ValueError("常驻条目合计最多 1500 字")
        return {
            "title": title,
            "keywords": keywords,
            "category": category,
            "content": content,
            "always_on": always_on,
            "priority": priority,
        }

    def create_entry(self, world_id, data):
        if not self.get(world_id):
            raise ValueError("世界不存在")
        fields = self._validate_entry(data, world_id)
        created_at = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO world_entries
                (world_id, title, keywords, category, content, always_on, priority, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(world_id),
                    fields["title"],
                    fields["keywords"],
                    fields["category"],
                    fields["content"],
                    fields["always_on"],
                    fields["priority"],
                    created_at,
                ),
            )
            entry_id = cursor.lastrowid
        return self.get_entry(entry_id)

    def update_entry(self, world_id, entry_id, data):
        entry = self.get_entry(entry_id)
        if not entry or int(entry["world_id"]) != int(world_id):
            raise ValueError("条目不存在")
        fields = self._validate_entry(data, world_id, entry_id=entry_id)
        with _session(self.db_path) as connection:
            connection.execute(
                """
                UPDATE world_entries
                SET title = ?, keywords = ?, category = ?, content = ?, always_on = ?, priority = ?
                WHERE id = ? AND world_id = ?
                """,
                (
                    fields["title"],
                    fields["keywords"],
                    fields["category"],
                    fields["content"],
                    fields["always_on"],
                    fields["priority"],
                    int(entry_id),
                    int(world_id),
                ),
            )
        return self.get_entry(entry_id)

    def get_entry(self, entry_id):
        with _session(self.db_path) as connection:
            row = connection.execute("SELECT * FROM world_entries WHERE id = ?", (int(entry_id),)).fetchone()
        return dict(row) if row else None

    def list_entries(self, world_id):
        with _session(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM world_entries WHERE world_id = ?
                ORDER BY always_on DESC, priority DESC, id ASC
                """,
                (int(world_id),),
            ).fetchall()
        return [dict(row) for row in rows]

    def delete_entry(self, world_id, entry_id):
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                "DELETE FROM world_entries WHERE id = ? AND world_id = ?",
                (int(entry_id), int(world_id)),
            )
            return cursor.rowcount == 1

    def entries_for_world(self, world_id):
        with _session(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT e.*, w.name AS world_name
                FROM world_entries e JOIN worlds w ON w.id = e.world_id
                WHERE e.world_id = ?
                """,
                (int(world_id),),
            ).fetchall()
        return [dict(row) for row in rows]


_TASK_JSON_COLUMNS = {
    "input_json": "input",
    "result_json": "result",
    "retrieved_json": "retrieved",
    "usage_json": "usage",
    "late_result_json": "late_result",
    "error_actions_json": "error_actions",
}


def _task_from_row(row) -> dict:
    data = dict(row)
    for column, key in _TASK_JSON_COLUMNS.items():
        data[key] = _load(data.pop(column, None))
    data["cancel_requested"] = bool(data.get("cancel_requested"))
    data["late_result_ignored"] = bool(data.get("late_result_ignored"))
    return data


def _saved_from_row(row) -> dict:
    data = dict(row)
    data["items"] = _load(data.pop("items_json", None)) or []
    data["consistency_checked"] = bool(data.get("consistency_checked"))
    data["consistency_notice"] = data.get("consistency_notice") or ""
    return data


def _insert_event(connection: sqlite3.Connection, task_id: str, state: str, detail: str = ""):
    """在调用方的事务内写状态事件，保证状态与事件同时提交。"""
    connection.execute(
        """
        INSERT INTO ai_task_events (task_id, seq, state, detail, at)
        SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ? FROM ai_task_events WHERE task_id = ?
        """,
        (task_id, state, (detail or "")[:500], utc_now(), task_id),
    )


class TaskRepository:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        init_db(self.db_path)

    # ---------- 写入 ----------

    def create_task(self, task: dict) -> dict:
        now = utc_now()
        with _session(self.db_path) as connection:
            connection.execute(
                """
                INSERT INTO ai_tasks
                (task_id, client_id, request_key, character_id, character_name, scene, choices,
                 status, outcome, error_code, error_message, error_actions_json, input_json,
                 result_json, retrieved_json, usage_json, late_result_json, provider, config_version,
                 latency_ms, cancel_requested, late_result_ignored, simulate,
                 created_at, updated_at, started_at, finished_at, saved_at, abandoned_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task["task_id"],
                    task["client_id"],
                    task["request_key"],
                    task.get("character_id"),
                    task["character_name"],
                    task["scene"],
                    task["choices"],
                    task.get("status", "queued"),
                    task.get("outcome"),
                    task.get("error_code"),
                    task.get("error_message"),
                    _dump(task.get("error_actions")),
                    _dump(task["input"]),
                    _dump(task.get("result")),
                    _dump(task.get("retrieved")),
                    _dump(task.get("usage")),
                    _dump(task.get("late_result")),
                    task.get("provider"),
                    task.get("config_version"),
                    task.get("latency_ms"),
                    1 if task.get("cancel_requested") else 0,
                    1 if task.get("late_result_ignored") else 0,
                    task.get("simulate"),
                    task.get("created_at", now),
                    task.get("updated_at", now),
                    task.get("started_at"),
                    task.get("finished_at"),
                    task.get("saved_at"),
                    task.get("abandoned_at"),
                ),
            )
            _insert_event(connection, task["task_id"], task.get("status", "queued"),
                           task.get("event_detail", "任务已创建：输入校验通过，等待执行"))
        return self.get_task(task["task_id"])

    def claim_task(self, task_id: str, detail: str = "开始执行：检索知识库并调用 AI 服务") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                SET status = 'processing', started_at = COALESCE(started_at, ?), updated_at = ?
                WHERE task_id = ? AND status = 'queued' AND cancel_requested = 0
                """,
                (now, now, task_id),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "processing", detail)
            return cursor.rowcount == 1

    def finish_success(self, task_id: str, *, outcome: str, result: dict, retrieved: list, usage: dict,
                       provider: str, config_version: str, latency_ms: float,
                       event_detail: str = "") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                SET status = 'succeeded', outcome = ?, result_json = ?, retrieved_json = ?,
                    usage_json = ?, provider = ?, config_version = ?, latency_ms = ?,
                    finished_at = ?, updated_at = ?
                WHERE task_id = ? AND status = 'processing' AND cancel_requested = 0
                """,
                (
                    outcome,
                    _dump(result),
                    _dump(retrieved),
                    _dump(usage),
                    provider,
                    config_version,
                    latency_ms,
                    now,
                    now,
                    task_id,
                ),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "succeeded", event_detail)
            return cursor.rowcount == 1

    def finish_failure(self, task_id: str, *, code: str, message: str, actions: list,
                       result: dict | None = None, retrieved: list | None = None,
                       usage: dict | None = None, provider: str | None = None,
                       config_version: str | None = None, latency_ms: float | None = None,
                       event_detail: str = "") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                SET status = 'failed', outcome = 'failed', error_code = ?, error_message = ?,
                    error_actions_json = ?, result_json = ?, retrieved_json = ?, usage_json = ?,
                    provider = COALESCE(?, provider), config_version = COALESCE(?, config_version),
                    latency_ms = COALESCE(?, latency_ms), finished_at = ?, updated_at = ?
                WHERE task_id = ? AND status = 'processing' AND cancel_requested = 0
                """,
                (
                    code,
                    message,
                    _dump(actions),
                    _dump(result),
                    _dump(retrieved),
                    _dump(usage),
                    provider,
                    config_version,
                    latency_ms,
                    now,
                    now,
                    task_id,
                ),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "failed", event_detail)
            return cursor.rowcount == 1

    def finish_cancelled(self, task_id: str, late_result: dict | None = None,
                         event_detail: str = "任务已取消") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                SET status = 'cancelled', late_result_ignored = ?,
                    late_result_json = COALESCE(?, late_result_json),
                    finished_at = COALESCE(finished_at, ?), updated_at = ?
                WHERE task_id = ? AND status IN ('queued', 'processing')
                """,
                (1 if late_result is not None else 0, _dump(late_result), now, now, task_id),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "cancelled", event_detail)
            return cursor.rowcount == 1

    def request_cancel(self, task_id: str) -> dict | None:
        """取消请求：排队中直接取消，处理中只置位，由任务线程在结果返回后判定。

        状态更新与事件写入在同一事务中完成，避免页面刚好看到“已取消”却缺少取消记录。
        """
        now = utc_now()
        with _session(self.db_path) as connection:
            row = connection.execute("SELECT status FROM ai_tasks WHERE task_id = ?", (task_id,)).fetchone()
            if not row:
                return None
            status = row["status"]
            if status == "queued":
                connection.execute(
                    """
                    UPDATE ai_tasks
                    SET status = 'cancelled', cancel_requested = 1, finished_at = ?, updated_at = ?
                    WHERE task_id = ? AND status = 'queued'
                    """,
                    (now, now, task_id),
                )
                _insert_event(connection, task_id, "cancelled", "任务尚未开始，已从队列取消，未调用模型")
            elif status == "processing":
                connection.execute(
                    "UPDATE ai_tasks SET cancel_requested = 1, updated_at = ? WHERE task_id = ? AND status = 'processing'",
                    (now, task_id),
                )
                _insert_event(
                    connection,
                    task_id,
                    "cancel_requested",
                    "用户请求取消：已停止界面等待；已发出的模型请求无法中断，迟到结果将被丢弃",
                )
        return self.get_task(task_id)

    def mark_saved(self, task_id: str, detail: str = "用户已保存结果") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                "UPDATE ai_tasks SET status = 'saved', saved_at = ?, updated_at = ? WHERE task_id = ? AND status = 'succeeded'",
                (now, now, task_id),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "saved", detail)
            return cursor.rowcount == 1

    def mark_manual(self, task_id: str, detail: str = "已转人工处理并保存") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                SET status = 'manual', saved_at = ?, updated_at = ?
                WHERE task_id = ? AND status IN ('failed', 'succeeded', 'cancelled')
                """,
                (now, now, task_id),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "manual", detail)
            return cursor.rowcount == 1

    def mark_abandoned(self, task_id: str, detail: str = "用户放弃本次结果，未保存任何内容") -> bool:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                UPDATE ai_tasks
                SET status = 'abandoned', abandoned_at = ?, updated_at = ?
                WHERE task_id = ? AND status IN ('failed', 'succeeded', 'cancelled')
                """,
                (now, now, task_id),
            )
            if cursor.rowcount == 1:
                _insert_event(connection, task_id, "abandoned", detail)
            return cursor.rowcount == 1

    def add_event(self, task_id: str, state: str, detail: str = ""):
        with _session(self.db_path) as connection:
            connection.execute(
                """
                INSERT INTO ai_task_events (task_id, seq, state, detail, at)
                SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ? FROM ai_task_events WHERE task_id = ?
                """,
                (task_id, state, detail[:500], utc_now(), task_id),
            )

    # ---------- 读取 ----------

    def get_task(self, task_id: str) -> dict | None:
        with _session(self.db_path) as connection:
            row = connection.execute("SELECT * FROM ai_tasks WHERE task_id = ?", (task_id,)).fetchone()
        return _task_from_row(row) if row else None

    def list_tasks(self, client_id: str, limit: int = 20) -> list[dict]:
        with _session(self.db_path) as connection:
            rows = connection.execute(
                "SELECT * FROM ai_tasks WHERE client_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (client_id, int(limit)),
            ).fetchall()
        return [_task_from_row(row) for row in rows]

    def list_events(self, task_id: str) -> list[dict]:
        with _session(self.db_path) as connection:
            rows = connection.execute(
                "SELECT seq, state, detail, at FROM ai_task_events WHERE task_id = ? ORDER BY seq",
                (task_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def find_active_task(self, client_id: str, request_key: str) -> dict | None:
        with _session(self.db_path) as connection:
            row = connection.execute(
                """
                SELECT * FROM ai_tasks
                WHERE client_id = ? AND request_key = ? AND status IN ('queued', 'processing')
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (client_id, request_key),
            ).fetchone()
        return _task_from_row(row) if row else None

    def find_recent_task(self, client_id: str, request_key: str, since: str) -> dict | None:
        with _session(self.db_path) as connection:
            row = connection.execute(
                """
                SELECT * FROM ai_tasks
                WHERE client_id = ? AND request_key = ? AND created_at >= ?
                  AND status IN ('succeeded', 'saved', 'manual')
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (client_id, request_key, since),
            ).fetchone()
        return _task_from_row(row) if row else None

    def find_cached_success(self, client_id: str, request_key: str, exclude_task_id: str) -> dict | None:
        with _session(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT * FROM ai_tasks
                WHERE client_id = ? AND request_key = ? AND task_id != ?
                  AND status IN ('succeeded', 'saved', 'manual')
                ORDER BY created_at DESC, rowid DESC LIMIT 10
                """,
                (client_id, request_key, exclude_task_id),
            ).fetchall()
        for row in rows:
            task = _task_from_row(row)
            result = task.get("result") or {}
            if result.get("items"):
                return task
        return None

    def count_active(self, client_id: str | None = None) -> int:
        with _session(self.db_path) as connection:
            if client_id is None:
                row = connection.execute(
                    "SELECT COUNT(*) AS n FROM ai_tasks WHERE status IN ('queued', 'processing')"
                ).fetchone()
            else:
                row = connection.execute(
                    "SELECT COUNT(*) AS n FROM ai_tasks WHERE client_id = ? AND status IN ('queued', 'processing')",
                    (client_id,),
                ).fetchone()
        return int(row["n"])

    # ---------- 维护 ----------

    def mark_interrupted(self) -> list[str]:
        """服务重启后，内存中的任务线程已不存在：把未完成任务标为失败，提示重新操作。"""
        now = utc_now()
        with _session(self.db_path) as connection:
            rows = connection.execute(
                "SELECT task_id FROM ai_tasks WHERE status IN ('queued', 'processing')"
            ).fetchall()
            task_ids = [row["task_id"] for row in rows]
            if task_ids:
                connection.execute(
                    """
                    UPDATE ai_tasks
                    SET status = 'failed', outcome = 'failed', error_code = 'server_restarted',
                        error_message = '服务重启导致任务中断，未完成的模型结果无法恢复，请重新发起任务。',
                        error_actions_json = ?, finished_at = ?, updated_at = ?
                    WHERE status IN ('queued', 'processing')
                    """,
                    (json.dumps(["retry", "use_rule", "manual"], ensure_ascii=False), now, now),
                )
                for task_id in task_ids:
                    _insert_event(connection, task_id, "failed", "服务重启：未完成任务已终止，需重新操作")
        return task_ids

    def delete_task(self, task_id: str) -> bool:
        with _session(self.db_path) as connection:
            connection.execute("DELETE FROM ai_task_events WHERE task_id = ?", (task_id,))
            connection.execute("DELETE FROM saved_results WHERE task_id = ?", (task_id,))
            cursor = connection.execute("DELETE FROM ai_tasks WHERE task_id = ?", (task_id,))
            return cursor.rowcount == 1

    def cleanup_tasks(self, cutoff: str) -> int:
        with _session(self.db_path) as connection:
            rows = connection.execute(
                """
                SELECT task_id FROM ai_tasks
                WHERE created_at < ? AND status NOT IN ('queued', 'processing')
                """,
                (cutoff,),
            ).fetchall()
            task_ids = [row["task_id"] for row in rows]
            if task_ids:
                placeholders = ",".join("?" for _ in task_ids)
                connection.execute(f"DELETE FROM ai_task_events WHERE task_id IN ({placeholders})", task_ids)
                connection.execute(f"DELETE FROM ai_tasks WHERE task_id IN ({placeholders})", task_ids)
        return len(task_ids)

    # ---------- 已保存结果 ----------

    def create_saved_result(self, *, task_id: str, client_id: str, origin: str, items: list,
                            note: str, character_name: str, scene: str,
                            consistency_checked: bool = False, consistency_notice: str = "") -> dict:
        now = utc_now()
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                """
                INSERT INTO saved_results
                (task_id, client_id, origin, items_json, note, character_name, scene,
                 consistency_checked, consistency_notice, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    task_id,
                    client_id,
                    origin,
                    _dump(items),
                    note,
                    character_name,
                    scene,
                    1 if consistency_checked else 0,
                    (consistency_notice or "")[:500],
                    now,
                ),
            )
            result_id = cursor.lastrowid
        return self.get_saved_result(result_id)

    def get_saved_result(self, result_id: int) -> dict | None:
        with _session(self.db_path) as connection:
            row = connection.execute("SELECT * FROM saved_results WHERE id = ?", (int(result_id),)).fetchone()
        return _saved_from_row(row) if row else None

    def find_saved_result_for_task(self, task_id: str) -> dict | None:
        with _session(self.db_path) as connection:
            row = connection.execute(
                "SELECT * FROM saved_results WHERE task_id = ? ORDER BY id DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        return _saved_from_row(row) if row else None

    def list_saved_results(self, client_id: str, limit: int = 50) -> list[dict]:
        with _session(self.db_path) as connection:
            rows = connection.execute(
                "SELECT * FROM saved_results WHERE client_id = ? ORDER BY created_at DESC, id DESC LIMIT ?",
                (client_id, int(limit)),
            ).fetchall()
        return [_saved_from_row(row) for row in rows]

    def delete_saved_result(self, result_id: int, client_id: str) -> bool:
        with _session(self.db_path) as connection:
            cursor = connection.execute(
                "DELETE FROM saved_results WHERE id = ? AND client_id = ?",
                (int(result_id), client_id),
            )
            return cursor.rowcount == 1

    def cleanup_saved_results(self, cutoff: str) -> int:
        with _session(self.db_path) as connection:
            cursor = connection.execute("DELETE FROM saved_results WHERE created_at < ?", (cutoff,))
            return cursor.rowcount
