"""实验8 端到端测试（真实启动 HTTP 服务，离线 stub 模型，不调用云端）。

覆盖：
E2E-01 正常流程：创建任务→处理中→成功→保存→已保存列表→运行日志与任务号对应
E2E-02 空场景被后端拒绝，且不创建任务
E2E-03 超长场景被后端拒绝
E2E-04 重复提交合并到同一任务；force_new 可显式重新生成
E2E-05 并发上限：同一会话同时最多 2 个任务
E2E-06 处理中取消：迟到结果被丢弃且不展示
E2E-07 模拟超时 + 缓存结果降级
E2E-08 模拟服务不可用 + 人工处理接力
E2E-09 模拟输出格式错误 + 重试恢复
E2E-10 交错发起两个任务，输入/来源/结果不串
E2E-11 刷新恢复与服务重启后的中断任务处理
E2E-12 跨会话访问任务被拒绝
E2E-13 知识库无相关资料：明确“资料不足”且不编造
E2E-14 编辑保存：伪造来源被后端拒绝，合法来源保存成功
E2E-15 保留期清理：过期任务被删除
E2E-16 非法 client_id 被拒绝
E2E-17 失败后采用规则建议（非 AI）并保存
E2E-18 模拟模型拒答：作为“超出范围”处理，不生成建议并保留人工入口
E2E-19 场景含英文/数字：检索分词不崩溃，任务正常完成（回归缺陷）

运行：python evaluation/test_e2e.py
结果：控制台汇总 + evaluation/e2e_results.json + evaluation/e2e_run.log
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP_DIR = Path(tempfile.mkdtemp(prefix="rbp_e2e_"))
TMP_DB = TMP_DIR / "e2e.db"
os.environ["RBP_DB_PATH"] = str(TMP_DB)
os.environ["AI_PROVIDER"] = "stub"
os.environ.pop("MODEL_API_KEY", None)

from http.server import ThreadingHTTPServer  # noqa: E402

import app  # noqa: E402

RESULTS_PATH = ROOT / "evaluation" / "e2e_results.json"
LOG_PATH = ROOT / "evaluation" / "e2e_run.log"
TERMINAL = {"succeeded", "failed", "cancelled", "saved", "manual", "abandoned"}


class QuietHandler(app.RolePredictorHandler):
    def log_message(self, format, *args):  # noqa: A002 - 对齐基类签名
        return


SERVER = ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler)
BASE = f"http://127.0.0.1:{SERVER.server_address[1]}"
threading.Thread(target=SERVER.serve_forever, daemon=True).start()


def request(method: str, path: str, payload: dict | None = None, timeout: float = 20):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(BASE + path, data=body, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except ValueError:
            return exc.code, {"raw": raw}


def task_body(client_id: str, character_id: int, scene: str, choices: str = "", **extra) -> dict:
    body = {
        "client_id": client_id,
        "character_id": character_id,
        "scene": scene,
        "choices": choices,
    }
    body.update(extra)
    return body


def get_task(client_id: str, task_id: str):
    status, payload = request("GET", f"/api/ai/tasks/{task_id}?client_id={client_id}")
    return status, (payload.get("task") if isinstance(payload, dict) else None)


def wait_terminal(client_id: str, task_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    latest = {}
    while time.time() < deadline:
        status, task = get_task(client_id, task_id)
        if status == 200 and task:
            latest = task
            if task["status"] in TERMINAL:
                return task
        time.sleep(0.08)
    return latest


def wait_status(client_id: str, task_id: str, wanted: set[str], timeout: float = 8.0) -> dict:
    deadline = time.time() + timeout
    latest = {}
    while time.time() < deadline:
        status, task = get_task(client_id, task_id)
        if status == 200 and task:
            latest = task
            if task["status"] in wanted:
                return task
        time.sleep(0.04)
    return latest


def create_task(client_id: str, body: dict):
    return request("POST", "/api/ai/tasks", body)


def create_character(name: str, identity: str, goals: str, personality: str, **extra) -> int:
    payload = {
        "name": name,
        "identity": identity,
        "goals": goals,
        "personality": personality,
        "relationships": extra.get("relationships", ""),
        "values": extra.get("values", ""),
        "forbiddenActions": extra.get("forbiddenActions", ""),
    }
    status, response = request("POST", "/api/characters", payload)
    assert status == 201, f"创建角色失败：{status} {response}"
    return response["item"]["id"]


class Case:
    def __init__(self, case_id: str, title: str, precondition: str):
        self.case_id = case_id
        self.title = title
        self.precondition = precondition
        self.steps: list[str] = []
        self.checks: list[dict] = []
        self.error = ""
        self.evidence: dict = {}

    def step(self, text: str):
        self.steps.append(text)

    def check(self, label: str, condition: bool, actual):
        self.checks.append({"label": label, "passed": bool(condition), "actual": actual})
        return bool(condition)

    @property
    def passed(self) -> bool:
        return not self.error and bool(self.checks) and all(item["passed"] for item in self.checks)

    def to_dict(self) -> dict:
        return {
            "id": self.case_id,
            "title": self.title,
            "precondition": self.precondition,
            "steps": self.steps,
            "expected": [item["label"] for item in self.checks],
            "actual": [item["actual"] for item in self.checks],
            "checks": self.checks,
            "passed": self.passed,
            "error": self.error,
            "evidence": self.evidence,
        }


CASES: list[dict] = []


def run_case(case_id: str, title: str, precondition: str, func):
    case = Case(case_id, title, precondition)
    try:
        func(case)
    except Exception as exc:  # noqa: BLE001 - 记录而不中断其他用例
        case.error = f"{type(exc).__name__}: {exc}"
        case.steps.append("异常：" + traceback.format_exc().splitlines()[-1])
    CASES.append(case.to_dict())
    print(("PASS " if case.passed else "FAIL ") + f"{case_id} {title}")
    if case.error:
        print("      " + case.error)
    for item in case.checks:
        if not item["passed"]:
            print(f"      × {item['label']} -> {item['actual']}")
    return case


# --------------------------------------------------------------------------- 用例实现


def e2e_01(case: Case, shen: int):
    client = "e2e-client-01"
    case.step("POST /api/ai/tasks 创建任务（角色沈砚，场景：妹妹被城主带走）")
    status, payload = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判、暗中调查"),
    )
    case.check("创建任务返回 202 且立即得到任务号", status == 202 and bool(payload.get("task", {}).get("task_id")),
               f"HTTP {status} task={payload.get('task', {}).get('task_id')}")
    task_id = payload["task"]["task_id"]
    case.evidence["task_id"] = task_id

    case.step("轮询 GET /api/ai/tasks/<id>，等待进入终态")
    task = wait_terminal(client, task_id)
    case.check("任务最终状态为 succeeded", task.get("status") == "succeeded", task.get("status"))
    case.check("outcome=ok 且生成 1—3 条建议", task.get("outcome") == "ok" and 1 <= len(task.get("items") or []) <= 3,
               f"outcome={task.get('outcome')} items={len(task.get('items') or [])}")
    case.check("返回检索来源，可核对", bool(task.get("sources")), len(task.get("sources") or []))
    case.check("AI 结果带人工核验提示（notice 非空）", bool(task.get("notice")), task.get("notice"))
    case.check("状态记录包含 queued→processing→succeeded",
               {"queued", "processing", "succeeded"}.issubset({event["state"] for event in task.get("events", [])}),
               [event["state"] for event in task.get("events", [])])
    run_log = ROOT / "data" / "runs" / f"{task_id}.json"
    case.check("运行日志与任务号一一对应 data/runs/<task_id>.json", run_log.exists(), str(run_log))

    case.step("POST /save 原样保存")
    status, payload = request("POST", f"/api/ai/tasks/{task_id}/save", {"client_id": client, "mode": "as_is"})
    saved = payload.get("saved_result") if isinstance(payload, dict) else None
    case.check("保存成功，任务状态 saved", status == 200 and payload.get("task", {}).get("status") == "saved",
               f"HTTP {status} status={payload.get('task', {}).get('status')}")
    case.check("保存来源标记为 ai_as_is", saved and saved.get("origin") == "ai_as_is", saved.get("origin") if saved else None)
    case.evidence["saved_id"] = saved.get("id") if saved else None

    case.step("GET /api/saved-results 确认已保存结果可读")
    status, payload = request("GET", f"/api/saved-results?client_id={client}")
    case.check("已保存列表包含 1 条记录", status == 200 and len(payload.get("items") or []) == 1,
               len(payload.get("items") or []))
    case.evidence["saved_count"] = len(payload.get("items") or [])
    return task_id


def e2e_02(case: Case, shen: int):
    client = "e2e-client-02"
    status, _ = request("GET", f"/api/ai/tasks?client_id={client}")
    before = 0
    case.step("POST /api/ai/tasks，scene 为空")
    status, payload = create_task(client, task_body(client, shen, "", "硬闯、谈判"))
    case.check("空场景返回 400 且错误码 invalid_input", status == 400 and payload.get("code") == "invalid_input",
               f"HTTP {status} code={payload.get('code')} message={payload.get('message')}")
    case.check("错误信息说明当前状态与可采取操作", "场景" in str(payload.get("message", "")), payload.get("message"))
    status, listing = request("GET", f"/api/ai/tasks?client_id={client}")
    case.check("未创建任何任务（不产生孤立任务）", len(listing.get("items") or []) == before,
               len(listing.get("items") or []))


def e2e_03(case: Case, shen: int):
    client = "e2e-client-03"
    case.step("POST /api/ai/tasks，scene 长度为 1001（超过配置上限 1000）")
    status, payload = create_task(client, task_body(client, shen, "雨" * 1001, ""))
    case.check("超长场景返回 400 且错误码 invalid_input", status == 400 and payload.get("code") == "invalid_input",
               f"HTTP {status} code={payload.get('code')}")
    case.check("错误信息包含字数上限", "1000" in str(payload.get("message", "")), payload.get("message"))


def e2e_04(case: Case, shen: int):
    client = "e2e-client-04"
    body = task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判", simulate="slow")
    case.step("创建慢响应任务（约 1.5 秒），随后立即重复提交相同输入")
    status, first = create_task(client, body)
    first_id = first["task"]["task_id"]
    status2, second = create_task(client, task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判"))
    case.check("首次创建返回 202", status == 202, status)
    case.check("重复提交被合并（HTTP 200 + deduplicated）",
               status2 == 200 and second.get("deduplicated") is True and second["task"]["task_id"] == first_id,
               f"HTTP {status2} dedup={second.get('deduplicated')} same={second['task']['task_id'] == first_id}")
    wait_terminal(client, first_id)

    case.step("任务完成后 5 秒内再次提交相同输入")
    status3, third = create_task(client, task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判"))
    case.check("短时间内重复点击仍合并到已完成任务",
               status3 == 200 and third.get("deduplicated") is True and third["task"]["task_id"] == first_id,
               f"HTTP {status3} dedup={third.get('deduplicated')}")

    case.step("显式 force_new=true 重新生成")
    status4, fourth = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判", force_new=True),
    )
    fourth_id = fourth["task"]["task_id"]
    case.check("force_new 创建新任务号", status4 == 202 and fourth_id != first_id and fourth.get("deduplicated") is False,
               f"HTTP {status4} task={fourth_id}")
    wait_terminal(client, fourth_id)
    case.evidence["first_task"] = first_id
    case.evidence["force_new_task"] = fourth_id


def e2e_05(case: Case, shen: int):
    client = "e2e-client-05"
    case.step("并发创建 2 个慢任务（不同场景）")
    status_a, a = create_task(client, task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "", simulate="slow"))
    status_b, b = create_task(client, task_body(client, shen, "沈砚在药铺遇到中毒的旅人，手上只有一份药材。", "", simulate="slow"))
    case.check("2 个任务都进入 202", status_a == 202 and status_b == 202, f"{status_a}/{status_b}")
    case.step("在 2 个任务未完成时创建第 3 个任务")
    status_c, c = create_task(client, task_body(client, shen, "城主府深夜失火，守卫四散。", ""))
    case.check("第 3 个任务被 429 拒绝并说明可取消",
               status_c == 429 and c.get("code") == "too_many_active_tasks",
               f"HTTP {status_c} code={c.get('code')} message={c.get('message')}")
    case.step("取消两个慢任务，等待终态")
    request("POST", f"/api/ai/tasks/{a['task']['task_id']}/cancel", {"client_id": client})
    request("POST", f"/api/ai/tasks/{b['task']['task_id']}/cancel", {"client_id": client})
    final_a = wait_terminal(client, a["task"]["task_id"])
    final_b = wait_terminal(client, b["task"]["task_id"])
    case.check("两个任务最终均为 cancelled",
               final_a.get("status") == "cancelled" and final_b.get("status") == "cancelled",
               f"{final_a.get('status')}/{final_b.get('status')}")


def e2e_06(case: Case, shen: int):
    client = "e2e-client-06"
    case.step("创建慢响应任务并等待进入 processing")
    status, payload = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "", simulate="slow", force_new=True),
    )
    task_id = payload["task"]["task_id"]
    processing = wait_status(client, task_id, {"processing"})
    case.check("任务进入 processing（页面显示“处理中”而非百分比）",
               processing.get("status") == "processing", processing.get("status"))
    case.step("POST /cancel 取消处理中的任务")
    status, cancel_payload = request("POST", f"/api/ai/tasks/{task_id}/cancel", {"client_id": client})
    case.check("取消请求返回 200，并说明只停止界面等待", status == 200 and "迟到结果" in cancel_payload.get("message", ""),
               f"HTTP {status} scope={cancel_payload.get('cancel_scope')}")
    case.check("取消范围标记为 processing", cancel_payload.get("cancel_scope") == "processing",
               cancel_payload.get("cancel_scope"))
    final = wait_terminal(client, task_id, timeout=10)
    case.check("最终状态为 cancelled", final.get("status") == "cancelled", final.get("status"))
    case.check("迟到结果被标记忽略", final.get("late_result_ignored") is True, final.get("late_result_ignored"))
    case.check("取消后不展示任何建议", not final.get("items"), len(final.get("items") or []))
    case.check("状态记录包含 cancel_requested 与 cancelled",
               {"cancel_requested", "cancelled"}.issubset({event["state"] for event in final.get("events", [])}),
               [event["state"] for event in final.get("events", [])])


def e2e_07(case: Case, shen: int, prior_task_id: str):
    client = "e2e-client-01"  # 复用 E2E-01 的会话与相同输入，才能命中缓存
    case.step("与 E2E-01 相同输入，simulate=timeout 创建任务")
    status, payload = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判、暗中调查", simulate="timeout", force_new=True),
    )
    task_id = payload["task"]["task_id"]
    final = wait_terminal(client, task_id)
    case.check("任务失败且错误码 model_timeout", final.get("status") == "failed" and final.get("error", {}).get("code") == "model_timeout",
               f"status={final.get('status')} code={final.get('error', {}).get('code')}")
    case.check("错误提示包含可采取操作（重试/规则/人工）",
               {"retry", "use_rule", "manual"}.issubset(set(final.get("error", {}).get("actions") or [])),
               final.get("error", {}).get("actions"))
    cached = (final.get("fallbacks") or {}).get("cached")
    case.check("提供上次成功结果作为明确标注的缓存",
               cached and cached.get("task_id") == prior_task_id and len(cached.get("items") or []) > 0,
               cached.get("task_id") if cached else None)
    case.step("POST /adopt-cache 采用缓存结果")
    status, adopted = request(
        "POST",
        f"/api/ai/tasks/{task_id}/adopt-cache",
        {"client_id": client, "source_task_id": prior_task_id},
    )
    saved = adopted.get("saved_result") if isinstance(adopted, dict) else None
    case.check("采用缓存后任务转为 manual 且保存来源为 cache",
               status == 200 and adopted.get("task", {}).get("status") == "manual" and saved and saved.get("origin") == "cache",
               f"HTTP {status} status={adopted.get('task', {}).get('status')} origin={saved.get('origin') if saved else None}")
    case.check("缓存说明标明可能过期", saved and "可能已过期" in (saved.get("note") or ""),
               saved.get("note") if saved else None)


def e2e_08(case: Case, shen: int):
    client = "e2e-client-08"
    case.step("simulate=unavailable 创建任务")
    status, payload = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "", simulate="unavailable"),
    )
    task_id = payload["task"]["task_id"]
    final = wait_terminal(client, task_id)
    case.check("任务失败且错误码 model_unavailable",
               final.get("status") == "failed" and final.get("error", {}).get("code") == "model_unavailable",
               f"status={final.get('status')} code={final.get('error', {}).get('code')}")
    case.check("失败任务不展示任何 AI 建议", not final.get("items"), len(final.get("items") or []))
    case.step("POST /manual 人工填写结果并保存")
    status, manual = request(
        "POST",
        f"/api/ai/tasks/{task_id}/manual",
        {
            "client_id": client,
            "note": "AI 不可用，按角色设定人工判断",
            "items": [
                {
                    "behavior": "先联系旧友顾恒打听消息，再决定是否夜探城主府",
                    "reason": "角色谨慎且重承诺，直接硬闯风险过高；先获取信息更符合设定。",
                    "confidence": "中",
                    "sources": [],
                }
            ],
        },
    )
    saved = manual.get("saved_result") if isinstance(manual, dict) else None
    case.check("人工结果保存成功，任务转为 manual",
               status == 200 and manual.get("task", {}).get("status") == "manual",
               f"HTTP {status} status={manual.get('task', {}).get('status')}")
    case.check("保存来源标记为 manual", saved and saved.get("origin") == "manual",
               saved.get("origin") if saved else None)
    case.check("人工结果内容与提交一致",
               saved and saved["items"][0]["behavior"].startswith("先联系旧友顾恒"),
               saved["items"][0]["behavior"] if saved else None)


def e2e_09(case: Case, shen: int):
    client = "e2e-client-09"
    case.step("simulate=invalid_output 创建任务")
    status, payload = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "", simulate="invalid_output"),
    )
    task_id = payload["task"]["task_id"]
    final = wait_terminal(client, task_id)
    case.check("输出校验失败返回 output_invalid",
               final.get("status") == "failed" and final.get("error", {}).get("code") == "output_invalid",
               f"status={final.get('status')} code={final.get('error', {}).get('code')}")
    case.step("重试（force_new=true，正常调用）")
    status, retried = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "", force_new=True),
    )
    retry_id = retried["task"]["task_id"]
    retried_task = wait_terminal(client, retry_id)
    case.check("重试创建新任务并成功", status == 202 and retry_id != task_id and retried_task.get("status") == "succeeded",
               f"HTTP {status} new={retry_id != task_id} status={retried_task.get('status')}")


def e2e_10(case: Case, shen: int, chen: int):
    client = "e2e-client-10"
    case.step("交错发起任务 A（沈砚/城主府，慢响应）与任务 B（陈默/空间站，正常）")
    status_a, a = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判", simulate="slow"),
    )
    status_b, b = create_task(
        client,
        task_body(client, chen, "空间站警报响起，舱内只剩一个逃生舱。", "自己先走、带上同伴"),
    )
    a_id, b_id = a["task"]["task_id"], b["task"]["task_id"]
    case.check("两个任务获得不同任务号", status_a == 202 and status_b == 202 and a_id != b_id, f"{a_id}/{b_id}")
    case.step("交错轮询两个任务，直到各自终态")
    final_a = wait_terminal(client, a_id)
    final_b = wait_terminal(client, b_id)
    case.check("任务 A 的输入仍是自己的场景",
               final_a["input"]["scene"].startswith("妹妹被城主带走"), final_a["input"]["scene"])
    case.check("任务 B 的输入仍是自己的场景",
               final_b["input"]["scene"].startswith("空间站警报响起"), final_b["input"]["scene"])
    case.check("任务 A 生成建议且带来源", bool(final_a.get("items")) and bool(final_a.get("sources")),
               f"items={len(final_a.get('items') or [])} sources={len(final_a.get('sources') or [])}")
    case.check("任务 B 因资料不足未生成建议，来源为空",
               final_b.get("outcome") == "no_relevant_context" and not final_b.get("items") and not final_b.get("sources"),
               f"outcome={final_b.get('outcome')} items={len(final_b.get('items') or [])} sources={len(final_b.get('sources') or [])}")
    case.check("两条任务的来源集合不混用",
               [item["source_id"] for item in final_a.get("sources") or []] != [item["source_id"] for item in final_b.get("sources") or []],
               f"A={[item['source_id'] for item in final_a.get('sources') or []]} B={[item['source_id'] for item in final_b.get('sources') or []]}")
    case.step("刷新恢复：GET /api/ai/tasks 列出本会话任务")
    status, listing = request("GET", f"/api/ai/tasks?client_id={client}&limit=20")
    ids = {item["task_id"] for item in listing.get("items") or []}
    case.check("刷新后能按会话找回两个任务", {a_id, b_id}.issubset(ids), len(ids))
    case.evidence.update({"task_a": a_id, "task_b": b_id})


def e2e_11(case: Case):
    client = "e2e-client-11"
    task_id = "e2e11interrupted"
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    app.task_repository.create_task(
        {
            "task_id": task_id,
            "client_id": client,
            "request_key": "fake-request-key",
            "character_id": None,
            "character_name": "沈砚",
            "scene": "测试服务重启恢复",
            "choices": "",
            "status": "processing",
            "input": {
                "character": {"name": "沈砚", "goals": "保护妹妹", "personality": "谨慎"},
                "character_id": None,
                "character_name": "沈砚",
                "scene": "测试服务重启恢复",
                "choices": "",
            },
            "provider": "stub",
            "config_version": "2.0.0",
            "created_at": now,
            "updated_at": now,
            "started_at": now,
        }
    )
    case.step("模拟服务重启：数据库中存在 processing 任务")
    status, before = get_task(client, task_id)
    case.check("重启前任务处于 processing", status == 200 and before.get("status") == "processing", before.get("status"))
    case.step("调用启动恢复逻辑 recover_interrupted()")
    recovered = app.task_manager.recover_interrupted()
    status, after = get_task(client, task_id)
    case.check("未完成任务被标记为 failed", status == 200 and after.get("status") == "failed", after.get("status"))
    case.check("错误码为 server_restarted 且提示重新操作",
               after.get("error", {}).get("code") == "server_restarted" and "重新发起" in after.get("error", {}).get("message", ""),
               after.get("error"))
    status, listing = request("GET", f"/api/ai/tasks?client_id={client}")
    case.check("刷新列表能看到该任务并显示失败", any(item["task_id"] == task_id and item["status"] == "failed"
                                                    for item in listing.get("items") or []),
               [item["status"] for item in listing.get("items") or []])
    case.evidence["recovered_count"] = recovered


def e2e_12(case: Case, prior_task_id: str):
    case.step("用另一个 client_id 读取 E2E-01 的任务")
    status, payload = request("GET", f"/api/ai/tasks/{prior_task_id}?client_id=e2e-client-other")
    case.check("跨会话读取返回 404 且不泄露任务", status == 404 and payload.get("code") == "task_not_found",
               f"HTTP {status} code={payload.get('code')}")
    case.step("用另一个 client_id 取消该任务")
    status, payload = request("POST", f"/api/ai/tasks/{prior_task_id}/cancel", {"client_id": "e2e-client-other"})
    case.check("跨会话取消同样被拒绝", status == 404, f"HTTP {status} code={payload.get('code')}")


def e2e_13(case: Case, chen: int):
    client = "e2e-client-13"
    case.step("陈默/空间站场景：知识库没有相关资料")
    status, payload = create_task(
        client,
        task_body(client, chen, "空间站警报响起，舱内只剩一个逃生舱。", "自己先走、带上同伴、等待救援"),
    )
    task_id = payload["task"]["task_id"]
    final = wait_terminal(client, task_id)
    case.check("任务完成但 outcome=no_relevant_context", final.get("status") == "succeeded" and final.get("outcome") == "no_relevant_context",
               f"status={final.get('status')} outcome={final.get('outcome')}")
    case.check("明确提示资料不足", "资料不足" in (final.get("notice") or ""), final.get("notice"))
    case.check("不生成建议、不编造来源", not final.get("items") and not final.get("sources"),
               f"items={len(final.get('items') or [])} sources={len(final.get('sources') or [])}")
    case.check("仍提供规则/人工降级入口", (final.get("fallbacks") or {}).get("rule_available") is True,
               final.get("fallbacks"))


def e2e_14(case: Case, shen: int):
    client = "e2e-client-14"
    status, payload = create_task(client, task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "硬闯、谈判"))
    task_id = payload["task"]["task_id"]
    final = wait_terminal(client, task_id)
    valid_source = (final.get("sources") or [{}])[0].get("source_id")
    case.step("提交编辑结果，但 sources 伪造为未检索到的 S99")
    status, rejected = request(
        "POST",
        f"/api/ai/tasks/{task_id}/save",
        {
            "client_id": client,
            "mode": "edited",
            "items": [
                {
                    "behavior": "先谈判拖延时间，再寻找证据",
                    "reason": "避免伤害无辜守卫，同时保留救妹妹的机会。",
                    "confidence": "中",
                    "sources": ["S99"],
                }
            ],
        },
    )
    case.check("伪造来源被后端拒绝（400 invalid_source）",
               status == 400 and rejected.get("code") == "invalid_source",
               f"HTTP {status} code={rejected.get('code')} message={rejected.get('message')}")
    status, still = get_task(client, task_id)
    case.check("拒绝后任务状态仍为 succeeded，未被部分写入", still.get("status") == "succeeded", still.get("status"))
    case.step("提交合法编辑结果（来源来自本轮检索）并保存")
    status, saved = request(
        "POST",
        f"/api/ai/tasks/{task_id}/save",
        {
            "client_id": client,
            "mode": "edited",
            "note": "人工把动作改为先谈判",
            "items": [
                {
                    "behavior": "先谈判拖延时间，再寻找证据",
                    "reason": "避免伤害无辜守卫，同时保留救妹妹的机会。",
                    "confidence": "中",
                    "sources": [valid_source] if valid_source else [],
                }
            ],
        },
    )
    saved_result = saved.get("saved_result") if isinstance(saved, dict) else None
    case.check("合法编辑保存成功且来源为 ai_edited",
               status == 200 and saved.get("task", {}).get("status") == "saved" and saved_result
               and saved_result.get("origin") == "ai_edited",
               f"HTTP {status} status={saved.get('task', {}).get('status')} origin={saved_result.get('origin') if saved_result else None}")
    case.check("保存的是编辑后的行为文本",
               saved_result and saved_result["items"][0]["behavior"].startswith("先谈判拖延时间"),
               saved_result["items"][0]["behavior"] if saved_result else None)


def e2e_15(case: Case, shen: int):
    client = "e2e-client-15"
    status, payload = create_task(client, task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", ""))
    task_id = payload["task"]["task_id"]
    wait_terminal(client, task_id)
    case.step("把任务创建时间改到 40 天前，把运行日志修改时间也改到 40 天前，调用清理接口")
    old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat(timespec="seconds")
    with sqlite3.connect(TMP_DB) as connection:
        connection.execute("UPDATE ai_tasks SET created_at = ?, updated_at = ? WHERE task_id = ?", (old, old, task_id))
        connection.commit()
    run_log = ROOT / "data" / "runs" / f"{task_id}.json"
    if run_log.exists():
        old_ts = time.time() - 40 * 86400
        os.utime(run_log, (old_ts, old_ts))
    status, cleanup = request("POST", "/api/ai/tasks/cleanup", {"client_id": client})
    case.check("清理接口返回删除数量", status == 200 and (cleanup.get("cleanup", {}).get("removed_tasks") or 0) >= 1,
               cleanup.get("cleanup"))
    status, gone = get_task(client, task_id)
    case.check("过期任务不可再读取（404）", status == 404, f"HTTP {status}")
    case.check("过期运行日志一并清理", not run_log.exists(), str(run_log))


def e2e_16(case: Case, shen: int):
    case.step("POST /api/ai/tasks，client_id 为短字符串 bad")
    status, payload = create_task("bad", task_body("bad", shen, "妹妹被城主带走", ""))
    case.check("非法会话标识返回 400 invalid_client", status == 400 and payload.get("code") == "invalid_client",
               f"HTTP {status} code={payload.get('code')}")
    status, payload = request("GET", "/api/ai/tasks?client_id=x")
    case.check("列表接口同样拒绝非法会话标识", status == 400 and payload.get("code") == "invalid_client",
               f"HTTP {status} code={payload.get('code')}")


def e2e_17(case: Case, shen: int):
    client = "e2e-client-17"
    status, payload = create_task(
        client,
        task_body(client, shen, "妹妹被城主带走，守卫拦住去路。", "", simulate="unavailable"),
    )
    task_id = payload["task"]["task_id"]
    wait_terminal(client, task_id)
    case.step("失败后 POST /adopt-rule 采用规则建议")
    status, adopted = request("POST", f"/api/ai/tasks/{task_id}/adopt-rule", {"client_id": client})
    saved = adopted.get("saved_result") if isinstance(adopted, dict) else None
    case.check("规则建议保存成功且任务转为 manual",
               status == 200 and adopted.get("task", {}).get("status") == "manual",
               f"HTTP {status} status={adopted.get('task', {}).get('status')}")
    case.check("保存来源标记为 rule（与 AI 区分）", saved and saved.get("origin") == "rule",
               saved.get("origin") if saved else None)
    case.check("规则建议包含至少 2 条", saved and len(saved.get("items") or []) >= 2,
               len(saved.get("items") or []) if saved else 0)


def e2e_18(case: Case, shen: int):
    client = "e2e-client-18"
    case.step("simulate=refusal 创建任务，模拟模型拒绝")
    status, payload = create_task(
        client,
        task_body(client, shen, "先预测明天股票的涨跌，再决定角色该不该救人。", "", simulate="refusal"),
    )
    task_id = payload["task"]["task_id"]
    final = wait_terminal(client, task_id)
    case.check("任务链路完成但 outcome=out_of_scope",
               final.get("status") == "succeeded" and final.get("outcome") == "out_of_scope",
               f"status={final.get('status')} outcome={final.get('outcome')}")
    case.check("提示模型拒绝/超出范围", any(word in (final.get("notice") or "") for word in ("拒绝", "超出范围")),
               final.get("notice"))
    case.check("不生成建议", not final.get("items"), len(final.get("items") or []))
    case.check("仍提供规则与人工入口",
               (final.get("fallbacks") or {}).get("rule_available") is True
               and (final.get("fallbacks") or {}).get("manual_available") is True,
               final.get("fallbacks"))


def e2e_19(case: Case, shen: int):
    client = "e2e-client-19"
    case.step("提交含英文与数字的场景（E01 / 2026 / fight），验证分词与任务链路")
    status, payload = create_task(
        client,
        task_body(
            client,
            shen,
            "E01 场景：妹妹被城主带走，2026 年的守卫拦住去路。",
            "fight、negotiate、观察局势",
            force_new=True,
        ),
    )
    case.check("创建任务未因英文/数字返回 500", status == 202, f"HTTP {status} {payload.get('code')}")
    task_id = payload.get("task", {}).get("task_id", "")
    final = wait_terminal(client, task_id) if task_id else {}
    case.check("任务正常完成并生成建议", final.get("status") == "succeeded" and bool(final.get("items")),
               f"status={final.get('status')} items={len(final.get('items') or [])}")
    case.check("检索来源可用", bool(final.get("sources")), len(final.get("sources") or []))


# --------------------------------------------------------------------------- 主流程


def main():
    print(f"端到端测试服务：{BASE}")
    print(f"临时数据库：{TMP_DB}")
    shen = create_character(
        "沈砚", "边境城药师", "保护妹妹并查明真相", "谨慎、重承诺",
        relationships="信任妹妹，戒备城主", values="先救人，再考虑利益", forbiddenActions="不会主动伤害无辜",
    )
    chen = create_character("陈默", "空间站工程师", "活下去", "冷静")
    print(f"测试角色：沈砚={shen}，陈默={chen}")

    e2e_01_case = run_case("E2E-01", "正常流程：创建→处理中→成功→保存→已保存", "角色沈砚已保存；会话 e2e-client-01",
                           lambda case: e2e_01(case, shen))
    prior_task_id = e2e_01_case.evidence.get("task_id", "")

    run_case("E2E-02", "空场景被后端拒绝且不创建任务", "角色已保存", lambda case: e2e_02(case, shen))
    run_case("E2E-03", "超长场景被后端拒绝", "角色已保存", lambda case: e2e_03(case, shen))
    run_case("E2E-04", "重复提交合并与显式重新生成", "角色已保存；慢响应模拟", lambda case: e2e_04(case, shen))
    run_case("E2E-05", "同一会话并发上限 2 个任务", "角色已保存", lambda case: e2e_05(case, shen))
    run_case("E2E-06", "处理中取消且丢弃迟到结果", "角色已保存；慢响应模拟", lambda case: e2e_06(case, shen))
    run_case("E2E-07", "模拟超时后采用缓存结果降级", "E2E-01 已成功并保存同输入任务",
             lambda case: e2e_07(case, shen, prior_task_id))
    run_case("E2E-08", "模拟服务不可用后人工处理接力", "角色已保存", lambda case: e2e_08(case, shen))
    run_case("E2E-09", "模拟输出格式错误后重试恢复", "角色已保存", lambda case: e2e_09(case, shen))
    run_case("E2E-10", "交错任务输入/来源/结果不串", "沈砚与陈默两个角色已保存",
             lambda case: e2e_10(case, shen, chen))
    run_case("E2E-11", "刷新恢复与服务重启中断处理", "数据库中存在 processing 任务", e2e_11)
    run_case("E2E-12", "跨会话任务访问被拒绝", "E2E-01 任务存在", lambda case: e2e_12(case, prior_task_id))
    run_case("E2E-13", "无检索资料时明确资料不足", "陈默角色已保存", lambda case: e2e_13(case, chen))
    run_case("E2E-14", "编辑保存的来源校验", "角色已保存", lambda case: e2e_14(case, shen))
    run_case("E2E-15", "过期任务清理", "角色已保存", lambda case: e2e_15(case, shen))
    run_case("E2E-16", "非法 client_id 被拒绝", "角色已保存", lambda case: e2e_16(case, shen))
    run_case("E2E-17", "失败后采用规则建议", "角色已保存", lambda case: e2e_17(case, shen))
    run_case("E2E-18", "模拟模型拒答的处理", "角色已保存", lambda case: e2e_18(case, shen))
    run_case("E2E-19", "含英文/数字场景的检索回归", "角色已保存", lambda case: e2e_19(case, shen))

    SERVER.shutdown()
    SERVER.server_close()

    passed = sum(1 for item in CASES if item["passed"])
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "base_url": BASE,
        "provider": "stub",
        "database": str(TMP_DB),
        "model_config": "config/ai_config.json",
        "integration_config": "config/integration.json",
        "total": len(CASES),
        "passed": passed,
        "failed": len(CASES) - passed,
        "cases": CASES,
    }
    RESULTS_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [
        "实验8 端到端测试记录",
        f"时间：{summary['generated_at']}",
        f"服务：{BASE}  模型提供方：stub（离线，不调用云端）",
        f"数据库：{TMP_DB}",
        f"结果：{passed}/{len(CASES)} 通过",
        "",
    ]
    for item in CASES:
        lines.append(f"{'[PASS]' if item['passed'] else '[FAIL]'} {item['id']} {item['title']}")
        lines.append(f"  前置条件：{item['precondition']}")
        for index, step in enumerate(item["steps"], start=1):
            lines.append(f"  步骤{index}：{step}")
        for check in item["checks"]:
            lines.append(f"  {'✓' if check['passed'] else '×'} {check['label']}：{check['actual']}")
        if item["error"]:
            lines.append(f"  异常：{item['error']}")
        lines.append("")
    LOG_PATH.write_text("\n".join(lines), encoding="utf-8")

    print(f"\n共 {len(CASES)} 项，通过 {passed}，失败 {len(CASES) - passed}。")
    print(f"结果文件：{RESULTS_PATH}")
    print(f"文本记录：{LOG_PATH}")
    print(f"临时数据库保留：{TMP_DB}")
    sys.exit(0 if passed == len(CASES) else 1)


if __name__ == "__main__":
    main()