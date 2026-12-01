"""配置驱动的 OpenAI Chat Completions 兼容客户端。

只负责一次模型请求与错误分类，密钥取自环境变量；超时、重试由调用方按配置执行。
失败时抛出可辨识的 RuntimeError 子类，便于上层记录与有限重试。
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class ModelError(RuntimeError):
    """模型调用失败基类。"""


class ModelAuthError(ModelError):
    """认证失败，不重试。"""


class ModelTimeoutError(ModelError):
    """连接或读取超时。"""


class ModelConnectionError(ModelError):
    """连接失败或服务不可用。"""


class ModelFormatError(ModelError):
    """返回内容无法解析。"""


class ModelClient:
    def __init__(self, model_config: dict):
        self.api_key = str(model_config.get("api_key", "")).strip()
        self.base_url = str(model_config.get("base_url", "")).rstrip("/")
        self.model = str(model_config.get("name", "")).strip()
        self.temperature = float(model_config.get("temperature", 0.2))
        self.max_tokens = int(model_config.get("max_tokens", 800))
        self.timeout = float(model_config.get("timeout_seconds", 30))

    def complete(self, system: str, user: str, json_mode: bool = False) -> tuple[str, dict]:
        if not self.api_key:
            raise ModelAuthError("未配置 MODEL_API_KEY，无法调用云端模型")

        # 部分兼容端点不支持 response_format；首次请求带上，若返回400/422且提示
        # response_format 字段，则去掉该参数重试一次，保证链路可用。
        for attempt in (0, 1):
            payload: dict = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                "temperature": self.temperature,
                "max_tokens": self.max_tokens,
            }
            if json_mode and attempt == 0:
                payload["response_format"] = {"type": "json_object"}

            request = urllib.request.Request(
                f"{self.base_url}/chat/completions",
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    body = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
                if exc.code in (401, 403):
                    raise ModelAuthError(f"模型接口认证失败 HTTP {exc.code}") from exc
                if (
                    json_mode
                    and attempt == 0
                    and exc.code in (400, 422)
                    and "response_format" in detail.lower()
                ):
                    continue  # 去掉 response_format 后重试
                raise ModelConnectionError(f"模型接口返回 HTTP {exc.code}: {detail}") from exc
            except urllib.error.URLError as exc:
                reason = getattr(exc, "reason", exc)
                if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                    raise ModelTimeoutError(f"模型调用超时：{reason}") from exc
                raise ModelConnectionError(f"模型接口连接失败：{reason}") from exc
            except (TimeoutError, ConnectionError) as exc:
                raise ModelTimeoutError(f"模型调用超时：{exc}") from exc

            try:
                content = body["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise ModelFormatError("模型返回缺少可读文本") from exc
            return str(content), body.get("usage", {})

        raise ModelConnectionError("模型接口多次调用失败")