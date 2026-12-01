"""运行日志：保存中间结果与错误，便于失败后定位具体步骤。

每次运行写入：
- data/runs/runs.jsonl          一行一条的摘要事件（可追加、可 grep）；
- data/runs/<run_id>.json        某次运行的完整中间结果（输入摘要、Prompt、检索片段、
                                 原始输出、解析结果、错误信息、耗时与Token）。

日志不回写密钥、模型密钥或完整环境变量。
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunLogger:
    def __init__(self, project_root: Path, runs_dir: Path | None = None):
        # 运行日志目录默认 data/runs；评测/测试可用环境变量 RBP_RUNS_DIR 或参数覆盖，
        # 把 Trace 隔离到独立目录，避免旧结果、历史运行与正式数据混在一起干扰比较。
        override = os.getenv("RBP_RUNS_DIR", "").strip()
        if override:
            self.runs_dir = Path(override)
        elif runs_dir is not None:
            self.runs_dir = Path(runs_dir)
        else:
            self.runs_dir = Path(project_root) / "data" / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.jsonl = self.runs_dir / "runs.jsonl"

    def start(self, run_id: str | None = None) -> str:
        run_id = run_id or uuid.uuid4().hex[:12]
        self.run_id = run_id
        self.started = time.perf_counter()
        return run_id

    def write_event(self, event: str, **fields) -> None:
        record = {
            "run_id": getattr(self, "run_id", "-"),
            "timestamp": _now(),
            "event": event,
            "elapsed_ms": round((time.perf_counter() - self.started) * 1000, 2),
            **fields,
        }
        with self.jsonl.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def save_full(self, payload: dict) -> Path:
        path = self.runs_dir / f"{getattr(self, 'run_id', 'unknown')}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def cleanup(self, retention_days: int) -> int:
        """按保留期删除单次运行的完整中间结果；runs.jsonl 作为轻量审计摘要保留。"""
        if retention_days <= 0:
            return 0
        cutoff = time.time() - retention_days * 86400
        removed = 0
        for path in self.runs_dir.glob("*.json"):
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError:
                continue
        return removed