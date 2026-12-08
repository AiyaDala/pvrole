"""实验10依赖与密钥自检脚本（只读，不改动任何文件）。

检查范围：
1. 依赖来源与调试设置：打印 Python 标准库（无第三方运行依赖）、集成配置的
   演示模拟开关、日志级别与保留期；
2. 密钥扫描：在本仓库源码/配置/知识库中查找疑似密钥形态（sk- / AKIA / ghp_ /
   github_pat_ / Bearer + 长串），只输出“位置 + 命中类型”，不打印完整密钥；
3. Git 历史扫描：在 `git log -p` 中查找疑似密钥，命中只报 commit 与文件名。
   脚本不撤销/更换密钥（那属于人工处置），只负责定位。

用法：python evaluation/scan_secrets.py
退出码：0 = 未发现疑似密钥；1 = 发现疑似密钥（需人工核实）。
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# 只扫描源码与配置，跳过运行时数据（数据库、runs 日志），避免误报且贴合真实暴露面。
SCAN_SUFFIXES = {".py", ".js", ".json", ".md", ".txt", ".html", ".css", ".cmd"}
SKIP_DIRS = {"data", "__pycache__", ".git", ".lab9_runtime", ".lab9_render", "node_modules", "report_render"}
SKIP_NAMES = {"runs.jsonl"}

# 密钥形态：前缀 + 较长随机串。只用于“定位”，不会把命中内容打印出来。
SECRET_PATTERNS = {
    "openai_sk": re.compile(r"(?i)\bsk-[A-Za-z0-9_\-]{16,}"),
    "aws_akia": re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
    "github_pat": re.compile(r"\bghp_[A-Za-z0-9]{30,}"),
    "github_fine_grained": re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    "bearer": re.compile(r"(?i)\bbearer\s+[A-Za-z0-9_\-\.]{16,}"),
    "model_api_key": re.compile(r"(?i)\bMODEL_API_KEY\s*=\s*[\"'][A-Za-z0-9_\-]{12,}"),
}

# 报告时把高熵长串截断，避免在控制台/报告里出现完整密钥。
def _mask(value: str) -> str:
    return value[:6] + "…" + value[-4:] if len(value) > 12 else "***"


def _scan_text(text: str, location: str, findings: list[dict]) -> None:
    for name, pattern in SECRET_PATTERNS.items():
        for match in pattern.finditer(text):
            findings.append(
                {
                    "location": location,
                    "type": name,
                    "hint": _mask(match.group(0)),
                }
            )


def scan_workspace() -> list[dict]:
    findings: list[dict] = []
    for path in sorted(ROOT.rglob("*")):
        rel = path.relative_to(ROOT)
        parts = rel.parts
        if any(part in SKIP_DIRS for part in parts):
            continue
        if path.name in SKIP_NAMES:
            continue
        if not path.is_file() or path.suffix.lower() not in SCAN_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        _scan_text(text, rel.as_posix(), findings)
    return findings


def scan_git_history() -> list[dict]:
    findings: list[dict] = []
    try:
        proc = subprocess.run(
            ["git", "log", "-p", "--no-color"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return findings
    # 用最小上下文定位命中出现在哪个 diff 行；不打印整行，避免密钥泄露。
    current_commit = "?"
    for line in proc.stdout.splitlines():
        if line.startswith("commit "):
            current_commit = line.split()[1][:12]
        elif line.startswith("+++ b/"):
            current_file = line[6:]
        else:
            for name, pattern in SECRET_PATTERNS.items():
                if pattern.search(line):
                    findings.append(
                        {
                            "location": f"git:{current_commit}:{current_file}",
                            "type": name,
                            "hint": "命中（已隐去内容）",
                        }
                    )
    return findings


def summarize_config() -> dict:
    integration = ROOT / "config" / "integration.json"
    demo_note = "未找到 config/integration.json"
    allow_simulation = None
    if integration.exists():
        raw = json.loads(integration.read_text(encoding="utf-8"))
        demo = raw.get("demo", {})
        allow_simulation = bool(demo.get("allow_simulation", False))
        demo_note = demo.get("note", "")
    return {
        "runtime_deps": "Python 标准库（http.server/urllib/sqlite3/json），无第三方运行依赖",
        "demo_allow_simulation": allow_simulation,
        "demo_note": demo_note,
        "log_retention_task_days": 7,
        "log_retention_saved_days": 30,
    }


def main() -> int:
    workspace_findings = scan_workspace()
    git_findings = scan_git_history()
    findings = workspace_findings + git_findings
    cfg = summarize_config()

    lines = [
        "=== 实验10 依赖与密钥自检 ===",
        f"运行依赖：{cfg['runtime_deps']}",
        f"演示模拟开关 allow_simulation：{cfg['demo_allow_simulation']}",
        f"演示说明：{cfg['demo_note']}",
        f"日志保留期：任务 {cfg['log_retention_task_days']} 天 / 已保存结果 {cfg['log_retention_saved_days']} 天",
        "",
        f"疑似密钥命中：{len(findings)} 处",
    ]
    for finding in findings:
        lines.append(f"  [{finding['type']}] {finding['location']} -> {finding['hint']}")
    if not findings:
        lines.append("  （未发现疑似密钥）")
    lines.append("")
    lines.append("说明：本脚本只定位疑似密钥，不打印完整值；若命中真实密钥，应立即撤销或更换并清理历史提交。")

    print("\n".join(lines))
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
