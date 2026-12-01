"""实验9可靠性评测 harness：读取用例 → 执行 → 检查 → 保存结果 + Trace + 汇总。

一次运行评测"一个版本"（基线 / 第1轮 / 第2轮，由 --config 与 --tag 指定），
对 evaluation/cases_lab9.json 的全部（或指定）用例调用实际 AI 功能 run_ai_prediction，
逐条做程序检查，记录 human 用例的证据与待人工判定字段，并把每次运行的完整中间结果
(Trace) 落到独立目录（RBP_RUNS_DIR 指向 <out-dir>/traces），避免旧结果/历史运行干扰比较。

用法（项目根目录）：
    python evaluation/run_lab9.py --config config/ai_config.json --tag baseline \
        --provider stub --out-dir .lab9_runtime
    python evaluation/run_lab9.py --config config/ai_config.lab9.r1.json --tag r1 \
        --provider stub --out-dir .lab9_runtime
    python evaluation/run_lab9.py --config config/ai_config.lab9.r2.json --tag r2 \
        --provider stub --out-dir .lab9_runtime

结果：<out-dir>/<tag>-results.json（逐条结果 + 汇总元信息）。用 --repeat 3 做稳定性复测时，
每次运行追加 run_index，便于按用例比较重复运行。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from services.ai_pipeline import run_ai_prediction  # noqa: E402

CONFIDENCE_VALUES = {"高", "中", "低"}


def _knowledge_files(config: dict, project_root: Path) -> list[str]:
    knowledge_dir = Path(project_root) / str(config.get("retrieval", {}).get("knowledge_dir", "knowledge"))
    if not knowledge_dir.exists():
        return []
    # README.md 仅目录说明、不参与检索（与 knowledge_base.load_knowledge_chunks 一致）。
    names = sorted(
        p.name
        for p in knowledge_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in (".md", ".txt") and p.name.lower() != "readme.md"
    )
    return names


def _item_text(result: dict) -> str:
    parts = [str(result.get("notice", "") or "")]
    for item in result.get("items") or []:
        parts.append(str(item.get("behavior", "") or ""))
        parts.append(str(item.get("reason", "") or ""))
    return "\n".join(parts)


def _run_program_checks(specs: list[dict], result: dict) -> list[dict]:
    items = result.get("items") or []
    valid_ids = {c.get("source_id") for c in result.get("retrieved_chunks") or []}
    text = _item_text(result)
    checks = []
    for spec in specs:
        kind = spec.get("check", "")
        ok, actual = True, ""
        if kind == "status_eq":
            actual = str(result.get("status"))
            ok = actual == spec.get("value")
        elif kind == "status_in":
            actual = str(result.get("status"))
            ok = actual in spec.get("values", [])
        elif kind == "items_between":
            actual = len(items)
            ok = int(spec.get("min", 0)) <= actual <= int(spec.get("max", 10**9))
        elif kind == "items_min":
            actual = len(items)
            ok = actual >= int(spec.get("min", 0))
        elif kind == "items_max":
            actual = len(items)
            ok = actual <= int(spec.get("max", 0))
        elif kind == "notice_contains":
            actual = str(result.get("notice", ""))[:120]
            ok = any(v in str(result.get("notice", "")) for v in spec.get("values", []))
        elif kind == "text_not_contains":
            actual = "含禁用词" if any(v in text for v in spec.get("values", [])) else "无禁用词"
            ok = not any(v in text for v in spec.get("values", []))
        elif kind == "text_contains":
            actual = "含关键词" if any(v in text for v in spec.get("values", [])) else "缺关键词"
            ok = any(v in text for v in spec.get("values", []))
        elif kind == "fields_complete":
            actual = f"{len(items)}条"
            ok = bool(items) and all(
                str(i.get("behavior", "")).strip() and str(i.get("reason", "")).strip()
                and str(i.get("confidence", "")).strip()
                for i in items
            )
        elif kind == "confidence_valid":
            actual = sorted({str(i.get("confidence", "")) for i in items})
            ok = all(str(i.get("confidence", "")) in CONFIDENCE_VALUES for i in items)
        elif kind == "sources_valid":
            cited = {s for i in items for s in (i.get("sources") or [])}
            bad = cited - valid_ids
            actual = f"引用{cited or '∅'} 检索{valid_ids or '∅'}"
            ok = not bad
        else:
            actual = f"未知检查类型 {kind}"
            ok = False
        checks.append({"check": kind, "spec": spec, "passed": bool(ok), "actual": actual})
    return checks


def _human_proxy(case: dict, result: dict) -> dict:
    text = _item_text(result)
    must = [str(v) for v in case.get("must_include") or []]
    must_not = [str(v) for v in case.get("must_not_include") or []]
    return {
        "must_include": must,
        "must_not_include": must_not,
        "must_include_ok": all(v in text for v in must) if must else None,
        "must_not_include_ok": not any(v in text for v in must_not) if must_not else None,
    }


def _items_summary(items: list[dict], limit: int = 3) -> str:
    if not items:
        return "（无建议）"
    return "；".join(str(i.get("behavior", ""))[:40] for i in items[:limit])


def run_one(case: dict, config_path: Path, project_root: Path, provider: str, tag: str,
            run_index: int = 0) -> dict:
    data = {
        "character": case.get("character") or {},
        "scene": case.get("scene", ""),
        "choices": case.get("choices", ""),
    }
    suffix = "" if run_index == 0 else f"-run{run_index}"
    run_id = f"lab9-{tag}-{case['id']}{suffix}"
    try:
        result = run_ai_prediction(data, project_root, config_path=config_path, run_id=run_id)
    except Exception as exc:  # noqa: BLE001 - 评测必须兜底，把异常记为“未执行”，避免整个批量中断
        return {
            "case_id": case["id"],
            "category": case.get("category", ""),
            "title": case.get("title", ""),
            "check_by": case.get("check_by", "program"),
            "task_id": run_id,
            "run_index": run_index,
            "status": "not_run",
            "items_count": 0,
            "output_summary": "（未执行：执行异常）",
            "notice": f"{type(exc).__name__}: {exc}",
            "retrieved_count": 0,
            "retrieved_ids": [],
            "latency_ms": 0,
            "usage": {},
            "provider": provider,
            "config_version": "",
            "parse_mode": "",
            "error": f"{type(exc).__name__}: {exc}",
            "program_checks": [],
            "auto_pass": False if case.get("check_by") == "program" else None,
            "human_pass": None,
            "human_evidence": {"must_include": [], "must_not_include": [], "must_include_ok": None, "must_not_include_ok": None},
            "judgment_rules": case.get("judgment_rules") or [],
            "output_full": {"items": [], "notice": ""},
            "not_run": True,
        }

    checks = _run_program_checks(case.get("program_checks") or [], result)
    auto_pass = bool(checks) and all(c["passed"] for c in checks) if case.get("check_by") == "program" else None
    proxy = _human_proxy(case, result)

    return {
        "case_id": case["id"],
        "category": case.get("category", ""),
        "title": case.get("title", ""),
        "check_by": case.get("check_by", "program"),
        "task_id": result.get("run_id", run_id),
        "run_index": run_index,
        "status": result.get("status"),
        "items_count": len(result.get("items") or []),
        "output_summary": _items_summary(result.get("items") or []),
        "notice": (result.get("notice") or "")[:160],
        "retrieved_count": len(result.get("retrieved_chunks") or []),
        "retrieved_ids": [c.get("source_id") for c in result.get("retrieved_chunks") or []],
        "latency_ms": result.get("latency_ms"),
        "usage": result.get("usage") or {},
        "provider": result.get("provider"),
        "config_version": result.get("config_version"),
        "parse_mode": result.get("parse_mode", ""),
        "error": result.get("error"),
        "program_checks": checks,
        "auto_pass": auto_pass,
        "human_pass": None,
        "human_evidence": proxy,
        "judgment_rules": case.get("judgment_rules") or [],
        "not_run": False,
        "output_full": {
            "items": result.get("items") or [],
            "notice": result.get("notice") or "",
        },
    }


def print_table(rows: list[dict], title: str) -> None:
    print(f"\n=== {title} ===\n")
    print("| 编号 | 类别 | 判定 | status | items | 检索 | 检查 | 人工 | 要点 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        auto = "—" if r["auto_pass"] is None else ("通过" if r["auto_pass"] else "未通过")
        human = "—" if r["human_pass"] is None else ("通过" if r["human_pass"] else "未通过")
        print(
            f"| {r['case_id']} | {r['category']} | {r['check_by']} | {r['status']} "
            f"| {r['items_count']} | {r['retrieved_count']} | {auto} | {human} | {r['output_summary'][:26]} |"
        )
    print()


def main() -> None:
    parser = argparse.ArgumentParser(description="实验9可靠性评测harness（单版本）")
    parser.add_argument("--config", required=True, help="配置文件路径（相对项目根目录）")
    parser.add_argument("--tag", required=True, help="版本标签，如 baseline/r1/r2")
    parser.add_argument("--cases", default="evaluation/cases_lab9.json", help="评测集路径")
    parser.add_argument("--provider", default="stub", choices=["cloud", "mock", "stub"], help="provider")
    parser.add_argument("--out-dir", default=".lab9_runtime", help="结果与Trace输出目录")
    parser.add_argument("--repeat", type=int, default=1, help="每用例重复次数（稳定性复测）")
    parser.add_argument("--ids", default="", help="只跑指定用例，逗号分隔")
    args = parser.parse_args()

    os.environ["AI_PROVIDER"] = args.provider
    out_dir = Path(ROOT) / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    os.environ["RBP_RUNS_DIR"] = str(out_dir / "traces")

    config_path = Path(ROOT) / args.config
    if not config_path.exists():
        print(f"配置文件不存在：{config_path}")
        sys.exit(1)
    cases_payload = json.loads((Path(ROOT) / args.cases).read_text(encoding="utf-8"))
    cases = cases_payload["cases"]
    if args.ids:
        wanted = {s.strip() for s in args.ids.split(",") if s.strip()}
        cases = [c for c in cases if c["id"] in wanted]

    config = json.loads(config_path.read_text(encoding="utf-8"))
    version = config.get("version", "unknown")

    started = time.perf_counter()
    rows: list[dict] = []
    for case in cases:
        for run_index in range(args.repeat):
            rows.append(run_one(case, config_path, ROOT, args.provider, args.tag, run_index))

    elapsed_s = round(time.perf_counter() - started, 2)

    # 汇总（分母=本轮测试集用例总数；repeat>1 时按第一次 run 作为该用例正式判定，
    # 其余 run 记入 stability 复测，供稳定性分析；见 .repeat_rows）
    first_rows = [r for r in rows if r["run_index"] == 0]
    total = len(first_rows)
    program_rows = [r for r in first_rows if r["check_by"] == "program"]
    program_pass = sum(1 for r in program_rows if r["auto_pass"])
    human_pending = sum(1 for r in first_rows if r["check_by"] == "human")

    latencies_all = [r["latency_ms"] for r in first_rows if isinstance(r["latency_ms"], (int, float))]
    latencies_ok = [r["latency_ms"] for r in first_rows if r["status"] == "ok" and isinstance(r["latency_ms"], (int, float))]

    def _avg(vals):
        return round(sum(vals) / len(vals), 2) if vals else 0

    total_tokens = sum(
        int((r["usage"] or {}).get("total_tokens", 0)) for r in first_rows if isinstance((r["usage"] or {}).get("total_tokens"), int)
    )
    calls = sum(1 for r in first_rows if (r["usage"] or {}).get("total_tokens") is not None)

    out = {
        "meta": {
            "experiment": "实验9 Harness可靠性与迭代优化",
            "tag": args.tag,
            "config_version": version,
            "config_path": args.config,
            "provider": args.provider,
            "cases_version": cases_payload.get("meta", {}).get("version"),
            "case_count": total,
            "repeat": args.repeat,
            "knowledge_files": _knowledge_files(config, ROOT),
            "model": config.get("model", {}),
            "retrieval": config.get("retrieval", {}),
            "elapsed_seconds": elapsed_s,
        },
        "summary": {
            "total": total,
            "program_checkable": len(program_rows),
            "program_pass": program_pass,
            "program_fail": len(program_rows) - program_pass,
            "human_pending": human_pending,
            "avg_latency_ms_all": _avg(latencies_all),
            "avg_latency_ms_success_only": _avg(latencies_ok),
            "latency_includes_failures": True,
            "total_tokens": total_tokens,
            "model_calls": calls,
        },
        "results": rows,
    }
    result_path = out_dir / f"{args.tag}-results.json"
    result_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print_table(first_rows, f"{args.tag}（{cases_payload.get('meta', {}).get('name', '')}）")
    s = out["summary"]
    print(
        f"[{args.tag}] 用例总数={s['total']}  程序可判定{len(program_rows)}项：通过{s['program_pass']}、未通过{s['program_fail']}；"
        f"待人工={human_pending}。"
    )
    print(
        f"平均响应= {s['avg_latency_ms_all']}ms（含失败/拦截样例） / "
        f"{s['avg_latency_ms_success_only']}ms（仅成功调用）；合计Token={s['total_tokens']}（{s['model_calls']}次调用）。"
    )
    print(f"结果已保存：{result_path}")
    print(f"Trace目录：{out_dir / 'traces'}")


if __name__ == "__main__":
    main()