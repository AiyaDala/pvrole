# 角色行为预测工具

个人软件“角色行为预测工具”：帮助小说、剧本、桌游创作者在给定角色档案与场景时，推演出若干“有理由、有依据、有置信度”的可能行为，用以检查角色行为是否自洽。项目使用 Python 标准库、SQLite 和原生 HTML/CSS/JavaScript，无第三方运行依赖（报告生成与图片渲染除外）。

## 功能概览

页面为单页应用，分为六块：

1. **创建角色档案**：名称、身份、主要目标、性格、能力与资源/弱点、关系、价值观与底线（含禁忌）、背景与秘密、所属世界，保存到本地 SQLite。
2. **世界观 / 世界书**：一个世界对应多个条目，按「常驻 + 关键词触发」注入，作为行为推演的硬约束（canon 优先）。
3. **发起 AI 行为推演**：选择角色并填写当前场景、次要目标（可选）与候选选择，以“任务”方式生成行为建议；“知识库增强回答”按钮会走检索 + 模型 + 引用校验的问答入口。
4. **AI 任务与人工接力**：任务状态为「排队中 → 处理中 → 已完成 / 失败 / 已取消」；完成后可保存、转人工或放弃；失败时可用规则建议、缓存结果或人工处理继续完成任务。
5. **已保存结果**：区分 AI 原样 / AI 编辑 / 人工 / 规则 / 缓存等来源。
6. **已保存角色**：查看已录入的角色档案。

> 行为结果会做世界观一致性标注（⚠ 冲突 W# / 符合 / 待核），并在保存时归档到已保存结果（`consistency_checked`/`consistency_notice` + 每条一致性）；无世界观或本地 mock/stub 模式时明确显示“未执行检查”，不伪装为通过。

> AI 结果只是可能性推测，必须核对来源并人工确认；服务只监听本机地址，项目没有账号体系。所有写操作都要求 `client_id`（页面首次打开时生成并保存在 localStorage），任务读取会校验归属，避免不同会话的任务号互相串用。

## 快速开始

```bash
python app.py
# 打开 http://127.0.0.1:8000
```

可选环境变量：

| 变量 | 默认 | 说明 |
|---|---|---|
| `RBP_HOST` | `127.0.0.1` | 监听地址 |
| `RBP_PORT` | `8000` | 监听端口 |
| `RBP_DB_PATH` | `data/role_predictor.db` | SQLite 数据库路径 |
| `AI_PROVIDER` | `cloud` | 模型提供方；设为 `stub` 可离线演示（不调用云端） |
| `MODEL_API_KEY` | 空 | 云端模型密钥；未配置时云端任务以 `model_unavailable` 失败 |
| `MODEL_BASE_URL` / `MODEL_NAME` | 见配置 | 覆盖服务地址与模型名 |

## 项目结构

```text
app.py                        HTTP 路由和启动入口（主线：/ 页面与 /api/ai/tasks 任务流）
services/                     业务与 AI 模块
  ai_pipeline.py              核心 AI 链路（校验/检索/Prompt/模型/输出校验/模拟），任务流内部复用
  world_book.py               世界观条目 -> 检索片段（常驻 + 关键词触发），并入检索结果
  consistency.py              世界观一致性审查（二次调用 + 条目编号确定性校验）
  rag_service.py              RAG 最小链路、引用校验与直接模型组入口
  knowledge_base.py           知识库分块加载
  security.py                 提示注入检测与文本脱敏
  task_service.py             任务状态机、去重、取消、降级、保存与清理
  model_client.py             OpenAI 兼容客户端（区分超时/认证/连接错误）
  output_parser.py            结构化输出解析与来源校验
  ai_config.py                核心 AI 配置加载、校验与环境变量注入
  integration_config.py       集成层配置加载
  run_logger.py               运行日志与中间结果落盘
  behavior_engine.py          规则版预测（非 AI 基线，/api/predict 与任务改用规则均使用）
storage/database.py           SQLite 初始化、角色/任务/事件/保存结果读写
templates/index.html          页面结构
static/app.js、style.css      前端交互与样式
config/ai_config.json         核心 AI 配置（模型/Prompt/参数，运行时读取）
config/ai_config.*.json       历史实验配置快照（v1/lab5/lab9，仅评测脚本引用）
config/integration.json       集成层配置（并发/去重/保留期/演示模拟开关）
knowledge/                    允许使用的知识库资料
evaluation/                   评测集、端到端测试与自测脚本
evaluation/baseline.py        规则预测的评测封装（非 AI 基线，仅评测脚本使用）
data/                         运行时生成的 SQLite 数据库与运行日志（已 gitignore）
```

## HTTP 接口

主要接口（详见 `app.py` 顶部说明）：

- **页面与资源**：`GET /`、`GET /static/app.js`、`GET /static/style.css`
- **角色**：`GET /api/characters`、`POST /api/characters`
- **预测/问答**：`POST /api/predict`（规则版，非 AI）、`POST /api/rag`（知识库增强，含引用校验）
- **任务**：
  - `POST /api/ai/tasks` 创建任务；`GET /api/ai/tasks?client_id=...` 列出任务；`GET /api/ai/tasks/<id>?client_id=...` 查询任务
  - `POST /api/ai/tasks/<id>/cancel|save|manual|adopt-rule|adopt-cache|abandon`
  - `DELETE /api/ai/tasks/<id>?client_id=...` 删除任务及其保存结果
  - `POST /api/ai/tasks/cleanup` 清理过期数据
- **已保存结果**：`GET /api/saved-results?client_id=...`、`DELETE /api/saved-results/<id>?client_id=...`
- **元信息**：`GET /api/meta`（轮询间隔、模拟开关、保留期等集成层配置）

## 配置说明

- `config/ai_config.json`：运行时读取，集中模型名、Prompt、检索与输出校验参数；密钥与服务地址通过环境变量注入，不写入仓库。
- `config/integration.json`：任务并发、去重窗口、数据保留期、轮询间隔与演示模拟开关；正式使用时可将 `demo.allow_simulation` 设 `false`。
- `config/ai_config.*.json`：历史实验配置快照，仅供 `evaluation/` 下的评测脚本复现，不参与运行时。

## 数据与日志

- `data/role_predictor.db`：角色、任务、任务事件、已保存结果（SQLite）。
- `data/runs/`：运行日志，`runs.jsonl` 为摘要事件，`<run_id>.json` 为单次运行的完整中间结果；按保留期清理，均已被 `.gitignore` 忽略。

## 评测

`evaluation/` 下提供自测与评测脚本，例如：

```bash
python evaluation/test_pipeline.py   # 核心链路与基线自测（默认 mock）
python evaluation/test_http.py       # HTTP 入口自测（默认 mock）
python evaluation/test_e2e.py        # 端到端任务流自测
python evaluation/run_eval.py --config config/ai_config.json --provider mock
```

`evaluation/baseline.py` 提供非 AI 基线封装；`cases*.json`、`results_*.json` 等为评测样例与历史结果。

仓库：https://github.com/AiyaDala/pvrole
