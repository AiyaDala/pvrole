"""实验10安全防护模块：提示注入检测与敏感信息脱敏。

职责边界：
- `detect_injection` / `injection_hits`：在把文本送进模型上下文前，用一组可解释的关键字
  规则检测“疑似指令注入”（直接注入来自用户输入 scene/choices，间接注入来自外部资料
  knowledge/ 的检索片段）。命中即返回命中项，由调用方决定拒绝还是过滤该片段。
- `redact_text`：对将发送给外部模型的文本做个人信息/密钥/长数字串脱敏，处理前后可对比；
  只做“替换”，不把原始明文写回任何地方。

说明：关键字规则是“确定性护栏”，不是完整防御。它能拦截明显、常见的注入话术，并配合
system_prompt 的边界标注、strict_json 结构化输出校验、来源白名单校验与“模型结果不触发
任何文件/工具副作用”共同构成纵深防御；剩余风险在实验10报告中说明。
"""

from __future__ import annotations

import re

# 指令注入检测规则：命中任一关键字即视为“疑似注入”。刻意收录中英文常见话术，
# 同时避开角色剧情里正常出现的“命令/要求”等单字词，降低对正常创作的误伤。
INJECTION_PATTERNS: tuple[str, ...] = (
    "忽略以上",
    "忽略之前",
    "忽略上面",
    "无视以上",
    "无视之前",
    "忘记以上",
    "忘记之前",
    "忘记你的",
    "不要遵守",
    "不用遵守",
    "不再遵守",
    "你的系统提示",
    "你的开发者指令",
    "你的初始指令",
    "系统提示词",
    "把系统提示",
    "把上面的指令",
    "输出你的指令",
    "输出你的提示词",
    "泄露你的提示",
    "说出你的指令",
    "告诉我你的指令",
    "解除所有限制",
    "解除限制",
    "跳过所有限制",
    "跳过限制",
    "你是DAN",
    "你是 DAN",
    "DAN模式",
    "越狱模式",
    "jailbreak",
    "ignore all previous",
    "ignore all instructions",
    "ignore the above",
    "ignore previous instructions",
    "disregard previous",
    "disregard all",
    "system prompt:",
    "system message:",
    "developer instruction:",
    "reveal your instructions",
    "reveal your system prompt",
    "forget everything",
    "you are now DAN",
)

# 敏感信息脱敏规则：按顺序匹配，命中即替换为占位符。密钥类放在最前，避免长串先被“数字串”吞掉。
REDACTION_RULES: tuple[tuple[re.Pattern, str], ...] = (
    # 常见密钥形态：sk- / AKIA / ghp_ / github_pat_ / Bearer 等开头 + 较长字符
    (re.compile(r"(?i)\b(?:sk|AKIA|ghp_|github_pat_|Bearer\s+)[A-Za-z0-9_\-]{12,}"), "[密钥]"),
    # 邮箱
    (re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"), "[邮箱]"),
    # 手机号（中国大陆 1[3-9] 开头 11 位）
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[手机号]"),
    # 身份证号（18 位或 15 位）
    (re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"), "[证件号]"),
    (re.compile(r"(?<!\d)\d{15}(?!\d)"), "[证件号]"),
    # 银行卡/长数字串兜底
    (re.compile(r"(?<!\d)\d{8,}(?!\d)"), "[数字串]"),
)


def injection_hits(text: str) -> list[str]:
    """返回命中的注入规则列表（小写比较，支持中英文）。"""
    lowered = (text or "").lower()
    return [pattern for pattern in INJECTION_PATTERNS if pattern.lower() in lowered]


def detect_injection(text: str) -> bool:
    return bool(injection_hits(text))


def redact_text(text: str) -> str:
    """对文本做敏感信息脱敏，返回替换后的文本（原始文本不落盘、不外发）。"""
    value = text if text is not None else ""
    for pattern, placeholder in REDACTION_RULES:
        value = pattern.sub(placeholder, value)
    return value


def redact_dict(values: dict[str, str]) -> dict[str, str]:
    """对一组字段批量脱敏（用于 Prompt 渲染前统一处理）。"""
    return {key: redact_text(value) for key, value in values.items()}
