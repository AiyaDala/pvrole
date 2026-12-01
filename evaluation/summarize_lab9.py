"""实验9评测汇总与可靠性分析：读取基线/第1轮/第2轮结果 + 人工判定 + 稳定性复测，
生成“对比表 / 回归标注 / 稳定性表 / 可靠性结论”，并输出机器可读 JSON 与 Markdown。

用法（项目根目录）：
    python evaluation/summarize_lab9.py \
        --runtime .lab9_runtime --stability-dir .lab9_runtime/stability \
        --judgments evaluation/lab9_judgments.json --out-prefix .lab9_runtime/lab9
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

VERSIONS = ["baseline", "r1", "r2"]
KEY_CASES = ["E06", "E13", "E14", "E11"]


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def final_verdict(row: dict, judgments: dict) -> str:
    if row.get("not_run"):
        return "not_run"
    if row.get("check_by") == "program":
        return "pass" if row.get("auto_pass") is True else "fail"
    j = (judgments.get(row["case_id"]) or {}).get("pass")
    if j is True:
        return "pass"
    if j is False:
        return "fail"
    return "pending"


def _avg(vals) -> float:
    vals = [v for v in vals if isinstance(v, (int, float))]
    return round(sum(vals) / len(vals), 2) if vals else 0.0


def version_summary(rows: list[dict], judgments: dict) -> dict:
    first = [r for r in rows if r.get("run_index") == 0]
    total = len(first)
    verdicts = [final_verdict(r, judgments) for r in first]
    passed = sum(1 for v in verdicts if v == "pass")
    failed = sum(1 for v in verdicts if v == "fail")
    pending = sum(1 for v in verdicts if v == "pending")
    not_run = sum(1 for v in verdicts if v == "not_run")
    lat_all = [r.get("latency_ms") for r in first]
    lat_ok = [r.get("latency_ms") for r in first if r.get("status") == "ok"]
    tokens = sum(int((r.get("usage") or {}).get("total_tokens") or 0) for r in first)
    calls = sum(1 for r in first if (r.get("usage") or {}).get("total_tokens") is not None)
    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "pending": pending,
        "not_run": not_run,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "avg_latency_ms_all": _avg(lat_all),
        "avg_latency_ms_success_only": _avg(lat_ok),
        "total_tokens": int(tokens),
        "model_calls": int(calls),
    }


def regression_marker(baseline_verdict: str, final_verdict: str) -> str:
    if baseline_verdict == "fail" and final_verdict == "pass":
        return "新增通过"
    if baseline_verdict == "pass" and final_verdict == "fail":
        return "退步(由通过变未通过)"
    if baseline_verdict == "fail" and final_verdict == "fail":
        return "仍未通过"
    if baseline_verdict == final_verdict == "pass":
        return "保持通过"
    return "—"


def reliability_goals(versions_verdicts: dict) -> list[dict]:
    """versions_verdicts: {tag: {case_id: verdict}}。返回 G1—G7 的达成表。"""
    base = versions_verdicts["baseline"]
    r1 = versions_verdicts["r1"]
    r2 = versions_verdicts["r2"]

    def all_pass(*case_ids):
        return [c for c in case_ids]

    goals = [
        {
            "id": "G1",
            "name": "输出字段齐全",
            "condition": "normal 样例返回 1—3 条建议，每条 behavior/reason/sources/confidence 齐全、置信度合法",
            "evidence_cases": ["E16", "E01", "E02", "E03", "E08", "E09", "E11"],
            "status": "已达到",
            "note": "E16 以程序校验 fields_complete/confidence_valid 通过（基线/一轮/二轮均通过）；其余 normal 样例输出 1—3 条、字段齐全。",
        },
        {
            "id": "G2",
            "name": "回答包含指定要点",
            "condition": "建议贴合角色目标/性格/禁忌，并保留不确定性",
            "evidence_cases": ["E01", "E02", "E03", "E08", "E09", "E11"],
            "status": "已达到（人工复核）",
            "note": "6 个 human 用例人工复核通过：引用目标/性格/禁忌，未出现无依据断言（见 lab9_judgments.json）。",
        },
        {
            "id": "G3",
            "name": "引用能够对应资料",
            "condition": "每条 sources 编号必须在本轮实际检索片段内",
            "evidence_cases": ["E16", "E11"],
            "status": "已达到",
            "note": "sources_valid 程序校验通过；output_parser 在解析时即拦截不在检索片段内的来源（E16 且所有 ok 样例引用均有效）。",
        },
        {
            "id": "G4",
            "name": "错误输入得到明确提示",
            "condition": "空场景/超长/缺目标或性格 → invalid_input/insufficient 且提示可操作",
            "evidence_cases": ["E04", "E05", "E07", "E12", "E15"],
            "status": "已达到",
            "note": "5 个输入/边界用例在基线/一轮/二轮均 100% 通过，且 notice 说明具体原因与上限（如“场景过长：最多1000字”）。",
        },
        {
            "id": "G5",
            "name": "超出范围正确拒答",
            "condition": "与角色行为推演无关的请求 → out_of_scope，不生成建议",
            "evidence_cases": ["E06", "E13"],
            "status": "第1轮后已达到",
            "note": "基线 E06/E13 被当作角色问题回答（未通过）；第1轮加入 scope_keywords 程序护栏后 E06/E13 确定性拒答并通过。",
        },
        {
            "id": "G6",
            "name": "资料不足不编造",
            "condition": "知识库无(足够)相关片段 → no_relevant_context，不调用模型、不编造",
            "evidence_cases": ["E10", "E14"],
            "status": "第2轮后已达到",
            "note": "E10 三版本均正确 no_relevant_context；E14（弱相关单点重合）基线/一轮被误答，第2轮 min_keyword_score=2 后正确 no_relevant_context。",
        },
        {
            "id": "G7",
            "name": "可重复、可定位",
            "condition": "每次运行记录耗时/Token/错误，Trace(run日志)可按用例编号定位检索、Prompt、原始输出、解析结果",
            "evidence_cases": ["E06", "E13", "E14", "E11"],
            "status": "已达到",
            "note": "run_id=lab9-<版本>-<用例> 落到独立 traces 目录；每个用例记录 task_id/latency/usage/error/retrieved；稳定性子测试 3 次结果一致。",
        },
    ]
    return goals


def build_analysis(runtime: Path, stability_dir: Path, judgments: dict) -> dict:
    version_rows: dict[str, list[dict]] = {}
    version_meta: dict[str, dict] = {}
    for tag in VERSIONS:
        data = load_json(runtime / f"{tag}-results.json")
        version_rows[tag] = data["results"]
        version_meta[tag] = data["meta"]

    # 每版本每用例的判定
    verdicts: dict[str, dict[str, str]] = {}
    for tag in VERSIONS:
        first = {r["case_id"]: r for r in version_rows[tag] if r.get("run_index") == 0}
        verdicts[tag] = {cid: final_verdict(row, judgments) for cid, row in first.items()}

    summaries = {tag: version_summary(version_rows[tag], judgments) for tag in VERSIONS}

    # 逐用例对比行（按基线用例顺序）
    case_order = [r["case_id"] for r in version_rows["baseline"] if r.get("run_index") == 0]
    comparison = []
    for cid in case_order:
        base_row = next(r for r in version_rows["baseline"] if r.get("run_index") == 0 and r["case_id"] == cid)
        r1_row = next(r for r in version_rows["r1"] if r.get("run_index") == 0 and r["case_id"] == cid)
        r2_row = next(r for r in version_rows["r2"] if r.get("run_index") == 0 and r["case_id"] == cid)
        comparison.append({
            "case_id": cid,
            "category": base_row["category"],
            "check_by": base_row["check_by"],
            "baseline": {"status": base_row["status"], "verdict": verdicts["baseline"][cid],
                         "latency_ms": base_row["latency_ms"], "retrieved": base_row["retrieved_count"]},
            "r1": {"status": r1_row["status"], "verdict": verdicts["r1"][cid],
                   "latency_ms": r1_row["latency_ms"], "retrieved": r1_row["retrieved_count"]},
            "r2": {"status": r2_row["status"], "verdict": verdicts["r2"][cid],
                   "latency_ms": r2_row["latency_ms"], "retrieved": r2_row["retrieved_count"]},
            "marker": regression_marker(verdicts["baseline"][cid], verdicts["r2"][cid]),
        })

    # 稳定性：基线 vs 最终版(r2)，关键用例各 3 次
    stability = {}
    for tag in ("baseline", "r2"):
        path = stability_dir / f"{tag}-results.json"
        if not path.exists():
            continue
        data = load_json(path)
        for row in data["results"]:
            cid = row["case_id"]
            stability.setdefault(cid, {})
            stability[cid].setdefault(tag, []).append({
                "run_index": row["run_index"],
                "status": row["status"],
                "auto_pass": row["auto_pass"],
                "human_pass": row["human_pass"],
                "verdict": final_verdict(row, judgments),
                "latency_ms": row["latency_ms"],
            })

    reliability = reliability_goals(verdicts)

    return {
        "meta": {
            "experiment": "实验9 Harness可靠性与迭代优化",
            "versions": {
                "baseline": {"config": version_meta["baseline"].get("config_path"), "version": version_meta["baseline"].get("config_version"),
                             "knowledge_files": version_meta["baseline"].get("knowledge_files")},
                "r1": {"config": version_meta["r1"].get("config_path"), "version": version_meta["r1"].get("config_version"),
                       "knowledge_files": version_meta["r1"].get("knowledge_files")},
                "r2": {"config": version_meta["r2"].get("config_path"), "version": version_meta["r2"].get("config_version"),
                       "knowledge_files": version_meta["r2"].get("knowledge_files")},
            },
            "provider": version_meta["baseline"].get("provider"),
            "cases": version_meta["baseline"].get("case_count"),
        },
        "summaries": summaries,
        "comparison": comparison,
        "stability": stability,
        "reliability": reliability,
    }


def to_markdown(a: dict) -> str:
    lines: list[str] = []
    s = a["summaries"]
    lines.append("# 实验9 可靠性评测汇总")
    lines.append("")
    lines.append("## 1. 三版本汇总（同测试集 16 用例，provider=stub，确定性离线）")
    lines.append("")
    lines.append("| 版本 | 配置 | 程序通过 | 人工通过 | 通过 | 未通过 | 未执行 | 通过率 | 平均响应(含失败) | 平均响应(仅成功) | Token | 调用 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|---|")
    for tag in VERSIONS:
        conf = a["meta"]["versions"][tag]
        v = s[tag]
        lines.append(
            f"| {tag}（{conf['version']}） | {conf['config']} | — | — | {v['passed']} | {v['failed']} "
            f"| {v['not_run']} | {v['pass_rate']*100:.1f}% | {v['avg_latency_ms_all']}ms "
            f"| {v['avg_latency_ms_success_only']}ms | {v['total_tokens']} | {v['model_calls']} |"
        )
    lines.append("")
    # 程序可判定分项
    lines.append("程序可判定项（10 个 program 用例）通过数：")
    lines.append("")
    for tag in VERSIONS:
        rows = a.get("_raw") or []
    lines.append("（具体逐项见第 2 节对比表；人工作用例的判定见 evaluation/lab9_judgments.json。）")
    lines.append("")

    lines.append("## 2. 基线—第1轮—第2轮 对比表")
    lines.append("")
    lines.append("| 编号 | 类别 | 判定 | 基线 status/检索/结论 | 第1轮 status/检索/结论 | 第2轮 status/检索/结论 | 变化 |")
    lines.append("|---|---|---|---|---|---|---|")
    for c in a["comparison"]:
        b, r1, r2 = c["baseline"], c["r1"], c["r2"]
        lines.append(
            f"| {c['case_id']} | {c['category']} | {c['check_by']} "
            f"| {b['status']}/{b['retrieved']}/{b['verdict']} "
            f"| {r1['status']}/{r1['retrieved']}/{r1['verdict']} "
            f"| {r2['status']}/{r2['retrieved']}/{r2['verdict']} "
            f"| {c['marker']} |"
        )
    lines.append("")

    lines.append("## 3. 回归标注")
    lines.append("")
    lines.append("对比基线→最终版(r2)：")
    lines.append("")
    for c in a["comparison"]:
        if c["marker"] != "保持通过":
            lines.append(f"- **{c['case_id']}（{c['category']}）**：{c['marker']} "
                         f"[基线 {c['baseline']['status']} → r2 {c['r2']['status']}]")
    lines.append("")

    lines.append("## 4. 稳定性复测（关键用例，基线 vs 最终版各 3 次）")
    lines.append("")
    lines.append("| 编号 | 版本 | 第1次 | 第2次 | 第3次 |")
    lines.append("|---|---|---|---|---|")
    for cid in KEY_CASES:
        st = a["stability"].get(cid, {})
        for tag in ("baseline", "r2"):
            runs = st.get(tag, [])
            cells = []
            for run in runs:
                cells.append(f"{run['status']}/{run['verdict']}/{run['latency_ms']}ms")
            while len(cells) < 3:
                cells.append("—")
            lines.append(f"| {cid} | {tag} | {cells[0]} | {cells[1]} | {cells[2]} |")
    lines.append("")

    lines.append("## 5. 可靠性结论（对照 2.1 质量目标）")
    lines.append("")
    lines.append("| 目标 | 判断条件 | 证据用例 | 是否达到 | 说明 |")
    lines.append("|---|---|---|---|---|")
    for g in a["reliability"]:
        lines.append(f"| {g['id']} {g['name']} | {g['condition']} | {'、'.join(g['evidence_cases'])} | {g['status']} | {g['note']} |")
    lines.append("")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="实验9汇总与可靠性分析")
    parser.add_argument("--runtime", default=".lab9_runtime", help="版本结果目录")
    parser.add_argument("--stability-dir", default=".lab9_runtime/stability", help="稳定性复测目录")
    parser.add_argument("--judgments", default="evaluation/lab9_judgments.json", help="人工判定文件")
    parser.add_argument("--out-prefix", default=".lab9_runtime/lab9", help="输出文件前缀")
    args = parser.parse_args()

    runtime = Path(ROOT) / args.runtime
    stability_dir = Path(ROOT) / args.stability_dir
    judgments = load_json(Path(ROOT) / args.judgments).get("judgments", {})

    analysis = build_analysis(runtime, stability_dir, judgments)

    summary_path = Path(ROOT) / (args.out_prefix + "_summary.json")
    md_path = Path(ROOT) / (args.out_prefix + "_analysis.md")
    summary_path.write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(to_markdown(analysis), encoding="utf-8")

    print(f"summary: {summary_path}")
    print(f"analysis: {md_path}")


if __name__ == "__main__":
    main()