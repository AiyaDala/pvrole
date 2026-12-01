"""实验7核心AI能力快速自测（不调用云端模型）。

覆盖：结构化输出解析（正常/超范围/信息不足/非法JSON）、非AI基线（空场景）、
端到端链路（空输入、mock正常、知识库无相关片段）。
运行：python evaluation/test_pipeline.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# 自测默认走 mock（不调用云端模型）；云端错误路径在下方单独覆盖。
os.environ.setdefault("AI_PROVIDER", "mock")

from services.ai_pipeline import run_ai_prediction  # noqa: E402
from services.baseline import baseline_predict  # noqa: E402
from services.output_parser import OutputInvalidError, parse_output  # noqa: E402

CFG = {"model": {"strict_json": True}, "output": {"max_behaviors": 3, "confidence_values": ["高", "中", "低"]}}

GOOD = '{"status":"ok","notice":"说明","items":[{"behavior":"先观察","reason":"谨慎","sources":["S1"],"confidence":"中"}]}'
SCOPE = '{"status":"out_of_scope","notice":"超出范围","items":[]}'
INSUF = '{"status":"insufficient","notice":"需要补充目标","items":[]}'
BAD = "这不是JSON"

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))


# 解析器
p = parse_output(GOOD, CFG, {"S1", "S2"})
check("parse-ok", p["status"] == "ok" and len(p["items"]) == 1, str(p))
check("parse-scope", parse_output(SCOPE, CFG)["status"] == "out_of_scope")
check("parse-insufficient", parse_output(INSUF, CFG)["status"] == "insufficient")
try:
    parse_output(BAD, CFG)
    check("parse-bad", False, "应抛出异常")
except OutputInvalidError:
    check("parse-bad", True, "非法JSON被拒绝")

# 基线
b = baseline_predict({"scene": ""})
check("baseline-empty-scene", b["status"] == "invalid_input", str(b["notice"]))
b = baseline_predict({"character": {"name": "沈砚"}, "scene": "妹妹被带走"})
check("baseline-normal", b["status"] == "ok" and len(b["items"]) >= 2, f"条数{len(b['items'])}")

# 端到端（mock）
r = run_ai_prediction({"scene": ""}, ROOT)
check("pipeline-empty-scene", r["status"] == "invalid_input", r["notice"])
r = run_ai_prediction(
    {
        "character": {"name": "沈砚", "goals": "保护妹妹", "personality": "谨慎", "forbiddenActions": "不伤害无辜"},
        "scene": "妹妹被城主带走",
        "choices": "硬闯、谈判、暗中调查",
    },
    ROOT,
)
check("pipeline-mock-normal-status", r["status"] == "ok", r["status"])
check("pipeline-mock-retrieved", len(r["retrieved_chunks"]) > 0, f"检索数{len(r['retrieved_chunks'])}")
r = run_ai_prediction(
    {
        "character": {"name": "陈默", "goals": "活下去", "personality": "冷静"},
        "scene": "空间站警报响起，舱内只剩一个逃生舱。",
        "choices": "自己先走、带上同伴、等待救援",
    },
    ROOT,
)
check("pipeline-no-context", r["status"] == "no_relevant_context", r["status"])
r = run_ai_prediction(
    {"character": {"name": "沈砚", "goals": "保护妹妹", "personality": ""}, "scene": "妹妹被城主带走"},
    ROOT,
)
check("pipeline-insufficient", r["status"] == "insufficient", r["status"])
# 回归：场景含英文/数字时，关键词分词曾把 findall 的字符串当作 match 对象，导致 500。
r = run_ai_prediction(
    {
        "character": {"name": "沈砚", "goals": "保护妹妹", "personality": "谨慎"},
        "scene": "E01 场景：妹妹被城主带走，2026 年的守卫拦住去路。",
        "choices": "fight、negotiate、观察",
    },
    ROOT,
)
check("pipeline-ascii-scene", r["status"] == "ok", r["status"])

# 云端路径错误处理：无密钥时应优雅返回 model_unavailable，而不是抛异常。
os.environ["AI_PROVIDER"] = "cloud"
os.environ["MODEL_API_KEY"] = ""
r = run_ai_prediction(
    {"character": {"name": "沈砚", "goals": "保护妹妹", "personality": "谨慎"}, "scene": "妹妹被城主带走"},
    ROOT,
)
check("cloud-no-key", r["status"] == "model_unavailable", r["status"])
os.environ["AI_PROVIDER"] = "mock"

failed = [r for r in results if not r[1]]
for name, ok, detail in results:
    print(("PASS" if ok else "FAIL"), name, detail)
print(f"\n共 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}。")
sys.exit(1 if failed else 0)