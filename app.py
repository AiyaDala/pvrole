"""角色行为预测工具的 HTTP 入口。

实验4的基础接口（角色档案、规则预测）保持不变；实验8新增以任务为中心的一组接口：

  POST   /api/ai/tasks                     创建任务（后端校验、去重、返回任务号）
  GET    /api/ai/tasks?client_id=...       列出本会话任务（刷新恢复）
  GET    /api/ai/tasks/<id>?client_id=...  查询任务状态/结果/来源/状态记录
  POST   /api/ai/tasks/<id>/cancel         取消任务
  POST   /api/ai/tasks/<id>/save           保存 AI 结果（原样或编辑后）
  POST   /api/ai/tasks/<id>/manual         人工处理结果
  POST   /api/ai/tasks/<id>/adopt-rule     改用规则建议（非 AI）
  POST   /api/ai/tasks/<id>/adopt-cache    采用上次成功结果（明确标注缓存）
  POST   /api/ai/tasks/<id>/abandon        放弃结果
  DELETE /api/ai/tasks/<id>?client_id=...  删除任务及其保存结果
  GET    /api/saved-results?client_id=...  已保存结果列表
  DELETE /api/saved-results/<id>?client_id=...
  GET    /api/meta                         集成层配置（轮询间隔、模拟开关、保留期）

所有写操作都要求 client_id（页面首次打开时生成并保存在 localStorage）；任务读取会
校验归属，避免不同会话的任务编号互相串用。服务只监听本机地址，项目没有账号体系。
"""

from __future__ import annotations

import json
import os
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from services.ai_config import load_config
from services.behavior_engine import predict_behaviors
from services.rag_service import answer_question
from services.task_service import TaskError, TaskManager
from storage.database import CharacterRepository, TaskRepository, WorldRepository

ROOT = Path(__file__).parent
HOST = os.getenv("RBP_HOST", "127.0.0.1")
PORT = int(os.getenv("RBP_PORT", "8000"))
DB_PATH = Path(os.getenv("RBP_DB_PATH", str(ROOT / "data" / "role_predictor.db")))
MAX_BODY_BYTES = 64 * 1024

repository = CharacterRepository(DB_PATH)
task_repository = TaskRepository(DB_PATH)
world_repository = WorldRepository(DB_PATH)
task_manager = TaskManager(ROOT, task_repository, repository, world_repository=world_repository)


def _error_payload(exc: TaskError) -> dict:
    return {
        "error": {"code": exc.code, "message": exc.message, "actions": exc.actions},
        # 兼容旧页面/脚本读取顶层 message。
        "code": exc.code,
        "message": exc.message,
        "actions": exc.actions,
    }


class RolePredictorHandler(BaseHTTPRequestHandler):
    server_version = "RolePredictor/8.0"

    def _send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path, content_type):
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > MAX_BODY_BYTES:
            raise TaskError("payload_too_large", "请求内容过大（上限 64KB）。", 413, ["edit_input"])
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise TaskError("invalid_json", "请求体不是合法的 UTF-8 JSON。", 400, []) from exc
        if not isinstance(data, dict):
            raise TaskError("invalid_json", "请求体必须是 JSON 对象。", 400, [])
        return data

    @staticmethod
    def _segments(path: str) -> list[str]:
        return [segment for segment in path.strip("/").split("/") if segment]

    def _client_id(self, query: dict, data: dict | None = None) -> str:
        data = data or {}
        value = data.get("client_id")
        if not value:
            values = query.get("client_id") or []
            value = values[0] if values else ""
        if not value:
            value = self.headers.get("X-Client-Id", "")
        return str(value or "")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        segments = self._segments(path)
        try:
            if path == "/":
                return self._send_file(ROOT / "templates" / "index.html", "text/html; charset=utf-8")
            if path == "/static/style.css":
                return self._send_file(ROOT / "static" / "style.css", "text/css; charset=utf-8")
            if path == "/static/app.js":
                return self._send_file(ROOT / "static" / "app.js", "application/javascript; charset=utf-8")
            if path == "/api/characters":
                return self._send_json({"items": repository.list_all()})
            if segments[:2] == ["api", "worlds"]:
                if len(segments) == 2:
                    return self._send_json({"items": world_repository.list_all()})
                if len(segments) == 3:
                    world = world_repository.get(segments[2])
                    if not world:
                        return self._send_json({"error": "世界不存在", "code": "not_found"}, 404)
                    return self._send_json({"item": world})
                if len(segments) == 4 and segments[3] == "entries":
                    return self._send_json({"items": world_repository.list_entries(segments[2])})
            if path == "/api/meta":
                return self._send_json({"meta": task_manager.meta()})
            if path == "/api/saved-results":
                items = task_manager.list_saved_results(self._client_id(query), int((query.get("limit") or ["50"])[0]))
                return self._send_json({"items": items})
            if segments[:3] == ["api", "ai", "tasks"]:
                client_id = self._client_id(query)
                if len(segments) == 3:
                    limit = int((query.get("limit") or ["20"])[0])
                    return self._send_json({"items": task_manager.list_tasks(client_id, limit)})
                if len(segments) == 4:
                    return self._send_json({"task": task_manager.get_task(client_id, segments[3])})
            self._send_json({"error": "未找到请求路径", "code": "not_found"}, 404)
        except TaskError as exc:
            self._send_json(_error_payload(exc), exc.http_status)
        except ValueError as exc:
            self._send_json({"error": str(exc), "code": "invalid_input", "message": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            self._send_json({"error": "服务器处理失败，请稍后重试", "code": "internal_error"}, 500)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        segments = self._segments(path)
        try:
            data = self._read_json()

            if path == "/api/characters":
                character = repository.create(data)
                return self._send_json({"item": character}, 201)
            if segments[:2] == ["api", "worlds"]:
                if len(segments) == 2:
                    world = world_repository.create(data)
                    return self._send_json({"item": world}, 201)
                if len(segments) == 4 and segments[3] == "entries":
                    entry = world_repository.create_entry(segments[2], data)
                    return self._send_json({"item": entry}, 201)
                if len(segments) == 5 and segments[3] == "entries":
                    entry = world_repository.update_entry(segments[2], segments[4], data)
                    return self._send_json({"item": entry})
            if path == "/api/predict":
                result = predict_behaviors(data)
                return self._send_json({"result": result})
            if path == "/api/rag":
                # RAG接口默认调用云端模型；未配置密钥时返回可读错误，不会静默伪造模型结果。
                result = answer_question(data, ROOT)
                error_code = result.get("error")
                if not error_code:
                    status = 200
                elif error_code in ("INVALID_INPUT", "INSUFFICIENT", "PROMPT_INJECTION"):
                    status = 400
                elif error_code in ("NO_RELEVANT_CONTEXT", "CITATION_INVALID", "CITATION_MISSING"):
                    status = 200  # 链路完成；页面需要显示资料不足/引用不可靠提示
                else:
                    status = 503
                return self._send_json(result, status)
            if path == "/api/ai/tasks/cleanup":
                return self._send_json({"cleanup": task_manager.cleanup()})
            if segments[:3] == ["api", "ai", "tasks"]:
                if len(segments) == 3:
                    client_id = self._client_id(query, data)
                    outcome = task_manager.create_task(
                        client_id,
                        data,
                        force_new=bool(data.get("force_new")),
                    )
                    return self._send_json(outcome, 200 if outcome.get("deduplicated") else 202)
                if len(segments) == 5:
                    task_id, action = segments[3], segments[4]
                    client_id = self._client_id(query, data)
                    if action == "cancel":
                        return self._send_json(task_manager.cancel_task(client_id, task_id))
                    if action == "save":
                        return self._send_json(task_manager.save_result(client_id, task_id, data))
                    if action == "manual":
                        return self._send_json(task_manager.submit_manual(client_id, task_id, data))
                    if action == "adopt-rule":
                        return self._send_json(task_manager.adopt_rule(client_id, task_id))
                    if action == "adopt-cache":
                        return self._send_json(task_manager.adopt_cache(client_id, task_id, data))
                    if action == "abandon":
                        return self._send_json(task_manager.abandon_task(client_id, task_id))
            self._send_json({"error": "未找到请求路径", "code": "not_found"}, 404)
        except TaskError as exc:
            self._send_json(_error_payload(exc), exc.http_status)
        except ValueError as exc:
            self._send_json({"error": str(exc), "code": "invalid_input", "message": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            self._send_json({"error": "服务器处理失败，请稍后重试", "code": "internal_error"}, 500)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        segments = self._segments(path)
        try:
            if segments[:2] == ["api", "worlds"]:
                if len(segments) == 3:
                    deleted = world_repository.delete(segments[2])
                    if not deleted:
                        return self._send_json({"error": "世界不存在", "code": "not_found"}, 404)
                    return self._send_json({"deleted": True})
                if len(segments) == 5 and segments[3] == "entries":
                    deleted = world_repository.delete_entry(segments[2], segments[4])
                    if not deleted:
                        return self._send_json({"error": "条目不存在", "code": "not_found"}, 404)
                    return self._send_json({"deleted": True})
            if segments[:3] == ["api", "ai", "tasks"] and len(segments) == 4:
                client_id = self._client_id(query)
                return self._send_json(task_manager.delete_task(client_id, segments[3]))
            if segments[:2] == ["api", "saved-results"] and len(segments) == 3:
                client_id = self._client_id(query)
                return self._send_json(task_manager.delete_saved_result(client_id, segments[2]))
            self._send_json({"error": "未找到请求路径", "code": "not_found"}, 404)
        except TaskError as exc:
            self._send_json(_error_payload(exc), exc.http_status)
        except ValueError as exc:
            self._send_json({"error": str(exc), "code": "invalid_input", "message": str(exc)}, 400)
        except Exception:
            traceback.print_exc()
            self._send_json({"error": "服务器处理失败，请稍后重试", "code": "internal_error"}, 500)

    def log_message(self, format, *args):
        print("[http] " + format % args)


def main():
    # 先把重启中断的任务标为失败，再清理过期数据，避免旧的中断任务绕过本次保留期检查。
    recovered = task_manager.recover_interrupted()
    task_manager.cleanup()
    server = ThreadingHTTPServer((HOST, PORT), RolePredictorHandler)
    print(f"角色行为预测工具已启动：http://{HOST}:{PORT}")
    print(f"数据库：{DB_PATH}")
    print(f"演示模拟：{'开启' if task_manager.meta()['simulation_enabled'] else '关闭'}")
    try:
        ai_config = load_config(ROOT)
        if str(ai_config["model"].get("provider")) == "cloud" and not ai_config["model"].get("api_key"):
            print("提示：未配置 MODEL_API_KEY，云端 AI 任务会以 model_unavailable 失败；")
            print("      离线演示可设置 AI_PROVIDER=stub 后重新启动。")
    except Exception:
        pass
    if recovered:
        print(f"已将 {recovered} 个因服务重启中断的任务标记为失败，页面会提示重新操作。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务器已停止")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
