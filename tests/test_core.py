"""最小回归测试：核心链路 + 世界观一致性 + 归一化/解析/DB。

运行：python tests/test_core.py
无第三方依赖，使用 stub 模型与临时目录，不联网、不污染 data/。
"""

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_DIR = ROOT / "tests" / "_tmp"
if TEST_DIR.exists():
    shutil.rmtree(TEST_DIR, ignore_errors=True)
TEST_DIR.mkdir(parents=True)

os.environ["AI_PROVIDER"] = "stub"
os.environ.pop("MODEL_API_KEY", None)
os.environ["RBP_RUNS_DIR"] = str(TEST_DIR / "runs")
os.environ["RBP_DB_PATH"] = str(TEST_DIR / "t.db")

from services.ai_config import load_config  # noqa: E402
from services.ai_pipeline import InputInvalidError, STATUS_INSUFFICIENT, prepare_request, run_ai_prediction  # noqa: E402
from services.character_utils import normalize_character  # noqa: E402
from services.consistency import check_world_consistency, parse_audit  # noqa: E402
from services.output_parser import OutputInvalidError, parse_output  # noqa: E402
from services.rag_service import answer_question  # noqa: E402
from services.request_utils import validate_input  # noqa: E402
from services.world_book import select_world_chunks  # noqa: E402
from storage.database import CharacterRepository  # noqa: E402

checks = 0
fails = 0


def check(name, cond, extra=""):
    global checks, fails
    checks += 1
    if cond:
        print("PASS", name)
    else:
        fails += 1
        print("FAIL", name, extra)


cfg = load_config(ROOT)

n = normalize_character({"character": {"name": "沈砚", "personality": "谨慎", "values": "先救人",
                                       "forbiddenActions": "不伤害无辜", "world_id": "3"}})
check("normalize 合并边界/世界", n["boundaries"] == "先救人；不伤害无辜" and n["world_id"] == 3, n)

check("validate 空场景", validate_input("", "", "", normalize_character({}), {})[0] == "invalid_input")
check("validate 缺性格", validate_input("s", "", "", {"personality": "", "goals": "x"}, {})[0] == "insufficient")
check("validate 通过", validate_input("s", "", "", {"personality": "谨慎", "goals": "x"}, {}) is None)

try:
    prepare_request({"character": {"name": "x", "personality": "谨慎"}, "scene": "s"}, cfg)
    check("prepare 缺目标 insufficient", False)
except InputInvalidError as exc:
    check("prepare 缺目标 insufficient", exc.code == STATUS_INSUFFICIENT, exc.code)

entries = [
    {"id": 1, "world_id": 1, "world_name": "边境城", "title": "宵禁", "keywords": "宵禁,入夜,城门",
     "content": "入夜禁止上街", "always_on": 0, "priority": 0},
    {"id": 2, "world_id": 1, "world_name": "边境城", "title": "世界基调", "keywords": "",
     "content": "低魔无起死回生", "always_on": 1, "priority": 0},
]
chunks = select_world_chunks(entries, "夜里城门已闭", always_on_max_count=5, always_on_max_chars=1500, top_k=3)
check("世界观常驻+关键词触发", [c["source_id"] for c in chunks] == ["W1", "W2"],
      [(c["source_id"], c["title"]) for c in chunks])

good = '{"status":"ok","notice":"x","items":[{"behavior":"观察","reason":"谨慎","sources":["S1"],"confidence":"中"}]}'
parsed = parse_output(good, cfg, {"S1"})
check("输出解析正常", parsed["status"] == "ok" and parsed["items"][0]["behavior"] == "观察")
try:
    parse_output('{"status":"ok","items":[{"behavior":"x","reason":"y","sources":["S9"],"confidence":"中"}]}', cfg, {"S1"})
    check("输出解析拒绝伪造来源", False)
except OutputInvalidError:
    check("输出解析拒绝伪造来源", True)

mapping = parse_audit('{"items":[{"index":1,"consistency":"conflict","conflicts":[{"entry_id":"W1","severity":"高","why":"宵禁"}]}]}', {"W1"}, 1)
check("一致性冲突解析", mapping[1]["consistency"] == "conflict" and mapping[1]["conflicts"][0]["entry_id"] == "W1")
mapping = parse_audit('{"items":[{"index":1,"consistency":"conflict","conflicts":[{"entry_id":"W99","severity":"高","why":"x"}]}]}', {"W1"}, 1)
check("一致性伪造编号降级", mapping[1]["consistency"] == "uncertain")
_, checked, _ = check_world_consistency({"world": {}}, "stub", entries, [{"behavior": "b", "reason": "r"}])
check("一致性本地模式不检查", checked is False)

data = {"character": {"name": "沈砚", "identity": "药师", "personality": "谨慎", "goals": "救妹妹", "world_id": 1},
        "scene": "夜里城门已闭", "choices": "", "secondary_goals": "", "world_entries": entries}
result = run_ai_prediction(data, ROOT, run_id="t_core_pipeline")
check("主链路 stub 返回建议", result["status"] == "ok" and bool(result["items"]), result.get("status"))
check("主链路引用世界条目", any(s.get("source_type") == "world" for s in result.get("retrieved_chunks", [])))
check("主链路本地模式未做一致性", result.get("consistency_checked") is False)

rag = answer_question({"character": {"name": "沈砚", "personality": "谨慎", "goals": "保护妹妹"},
                       "scene": "妹妹被城主带走", "choices": ""}, ROOT)
check("RAG 入口可用", not rag.get("error") and bool(rag.get("answer")), rag.get("error"))

db = TEST_DIR / "t.db"
chars = CharacterRepository(db)
created = chars.create({"name": "沈砚", "identity": "药师", "personality": "谨慎",
                        "capabilities": "识毒", "boundaries": "不伤无辜", "background": "幼年失火", "world_id": None})
check("DB 新字段落库", created["capabilities_text"] == "识毒" and created["background_text"] == "幼年失火")

print(f"{checks} checks, {fails} failed")
shutil.rmtree(TEST_DIR, ignore_errors=True)
sys.exit(1 if fails else 0)
