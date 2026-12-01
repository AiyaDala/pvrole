"""核心AI能力HTTP入口集成自测（本机127.0.0.1随机端口，不调用云端模型）。

覆盖：页面、角色保存与读取、规则预测、AI端到端（mock）正常与错误输入。
运行：python evaluation/test_http.py
"""

from __future__ import annotations

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["AI_PROVIDER"] = "mock"

from http.server import ThreadingHTTPServer  # noqa: E402

import app  # noqa: E402


def _start_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.RolePredictorHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _request(base, method, path, data=None):
    body = json.dumps(data, ensure_ascii=False).encode("utf-8") if data is not None else None
    req = urllib.request.Request(base + path, data=body, method=method)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def _json(text):
    return json.loads(text)


def main():
    server, base = _start_server()
    results = []

    def check(name, cond, detail=""):
        results.append((name, bool(cond), detail))
        print(("PASS" if cond else "FAIL"), name, detail)

    try:
        status, body = _request(base, "GET", "/")
        check("GET / 返回页面", status == 200 and "角色行为预测工具" in body, f"HTTP {status}")

        status, body = _request(base, "POST", "/api/characters", {
            "name": "沈砚", "identity": "边境城药师",
            "goals": "保护妹妹", "personality": "谨慎",
            "relationships": "信任妹妹", "values": "先救人", "forbiddenActions": "不伤害无辜",
        })
        payload = _json(body)
        check("保存角色", status == 201 and bool(payload.get("item", {}).get("id")), f"HTTP {status}")

        status, body = _request(base, "GET", "/api/characters")
        payload = _json(body)
        check("读取角色列表", status == 200 and len(payload.get("items", [])) >= 1, f"条数{len(payload.get('items', []))}")

        status, body = _request(base, "POST", "/api/ai", {
            "character": {"name": "沈砚", "goals": "保护妹妹", "personality": "谨慎", "forbiddenActions": "不伤害无辜"},
            "scene": "妹妹被城主带走", "choices": "硬闯、谈判、暗中调查",
        })
        payload = _json(body)
        check("AI端到端正常(mock)", status == 200 and payload.get("status") == "ok", f"status={payload.get('status')}")

        status, body = _request(base, "POST", "/api/ai", {"character": {"name": "沈砚"}, "scene": ""})
        payload = _json(body)
        check("AI端到端空场景", status == 400 and payload.get("status") == "invalid_input", f"HTTP {status} status={payload.get('status')}")

        status, body = _request(base, "POST", "/api/predict", {
            "character": {"name": "沈砚", "goals": "保护妹妹"},
            "scene": "妹妹被城主带走", "choices": "",
        })
        payload = _json(body)
        check("规则预测", status == 200 and len(payload.get("result", {}).get("items", [])) >= 2, f"HTTP {status}")
    finally:
        server.shutdown()
        server.server_close()

    failed = [r for r in results if not r[1]]
    print(f"\n共 {len(results)} 项，通过 {len(results) - len(failed)}，失败 {len(failed)}。")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()