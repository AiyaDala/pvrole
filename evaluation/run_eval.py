"""实验7评测运行器：对同一批评测样例运行“非AI基线”与“核心AI原型”，输出统一对比表。

用法（在项目根目录）：
    python evaluation/run_eval.py --config config/ai_config.json --provider mock
    python evaluation/run_eval.py --config config/ai_config.v1.json --provider mock

结果写入 evaluation/results_<config版本>.json，并打印Markdown对比表。
provider=mock 时原型只跑检索与Prompt组织（不调用云端模型）；provider=cloud 需先配置 MODEL_API_KEY。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.ai_pipeline import run_ai_prediction  # noqa: E402
from services.baseline import baseline_predict  # noqa: E402


def _items_summary(items: list[dict], limit: int = 3) -> str:
    if not items:
        return "（无建议）"
    return "；".join(item.get("behavior", "")[:40] for item in items[:limit])


def _run_one(case: dict, config_path: Path, provider: str) -> dict:
    data = {
        "character": case.get("character") or {},
        "scene": case.get("scene", ""),
        "choices": case.get("choices", ""),
    }
    baseline = baseline_predict(data)
    ai = run_ai_prediction(data, ROOT, config_path)
    expected_status = case.get("expected_program_status")
    program_pass = None
    if expected_status:
        program_pass = ai.get("status") == expected_status
    return {
        "id": case["id"],
        "category": case["category"],
        "title": case["title"],
        "check_by": case.get("check_by", "human"),
        "expected_program_status": expected_status,
        "program_pass": program_pass,
        "baseline_status": baseline.get("status"),
        "baseline_items": len(baseline.get("items", [])),
        "baseline_summary": _items_summary(baseline.get("items", [])),
        "ai_status": ai.get("status"),
        "ai_items": len(ai.get("items", [])),
        "ai_summary": _items_summary(ai.get("items", [])),
        "ai_notice": (ai.get("notice", "") or "")[:120],
        "retrieved_count": len(ai.get("retrieved_chunks", [])),
        "latency_ms": ai.get("latency_ms"),
        "usage": ai.get("usage", {}),
        "provider": ai.get("provider"),
        "config_version": ai.get("config_version"),
        "error": ai.get("error"),
    }


def _print_table(rows: list[dict], config_version: str, provider: str) -> None:
    print(f"\n=== 评测结果：配置 {config_version} · provider={provider} ===\n")
    print("| 编号 | 类别 | 基线状态/条数 | 原型状态/条数 | 期望(程序) | 程序判定 | 检索数 | 原型要点 |")
    print("|---|---|---|---|---|---|---|---|")
    for row in rows:
        prog = row["program_pass"]
        prog_text = "—" if prog is None else ("通过" if prog else "未通过")
        print(
            f"| {row['id']} | {row['category']} | {row['baseline_status']}/{row['baseline_items']} "
            f"| {row['ai_status']}/{row['ai_items']} | {row['expected_program_status'] or '—'} "
            f"| {prog_text} | {row['retrieved_count']} | {row['ai_summary'][:40]} |"
        )
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="实验7评测运行器")
    parser.add_argument("--config", default="config/ai_config.json", help="配置文件路径")
    parser.add_argument("--provider", default="mock", choices=["mock", "cloud"], help="原型provider")
    parser.add_argument("--cases", default="evaluation/cases.json", help="评测集路径")
    args = parser.parse_args()

    os.environ["AI_PROVIDER"] = args.provider

    config_path = Path(ROOT) / args.config
    if not config_path.exists():
        print(f"配置文件不存在：{config_path}")
        sys.exit(1)

    cases_payload = json.loads((Path(ROOT) / args.cases).read_text(encoding="utf-8"))
    cases = cases_payload["cases"]
    version = json.loads(config_path.read_text(encoding="utf-8")).get("version", "unknown")

    rows = [_run_one(case, config_path, args.provider) for case in cases]

    out = (Path(ROOT) / "evaluation" / f"results_{version}.json")
    out.write_text(
        json.dumps({"meta": {"cases_version": cases_payload.get("meta", {}).get("version"), "config_version": version, "provider": args.provider}, "results": rows},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    _print_table(rows, version, args.provider)
    print(f"结果已保存：{out}")
    program_checks = [r for r in rows if r["program_pass"] is not None]
    if program_checks:
        passed = sum(1 for r in program_checks if r["program_pass"])
        print(f"程序可判定项：{passed}/{len(program_checks)} 通过。")


if __name__ == "__main__":
    main()