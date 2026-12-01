# 角色行为预测工具

个人软件“角色行为预测工具”：帮助小说、剧本、桌游创作者在给定角色档案与场景时，推演出若干“有理由、有依据、有置信度”的可能行为，用以检查角色行为是否自洽。项目使用 Python 标准库、SQLite 和原生 HTML/CSS/JavaScript，无第三方运行依赖（报告生成与图片渲染除外）。

## 已实现

- 本地 Web 服务（`python app.py`，`http://127.0.0.1:8000`）
- 角色档案创建/读取（SQLite）
- 规则版行为预测（非AI基线）
- RAG链路（知识库加载、关键词检索、Prompt组织、云端模型调用）
- 实验7：核心AI能力端到端原型（校验→检索→Prompt→模型→输出校验→记录）
- **实验8：任务化 AI 能力集成**（见下）：任务状态机、轮询、取消与迟到结果、重复提交合并、
  刷新恢复、编辑保存、人工接力、规则/缓存降级、错误提示与数据保留清理
- **实验9：可靠性评测与迭代优化**（见下）：16用例评测集、可重复 harness、基线+两轮迭代、
  回归与稳定性复测、可靠性结论

## 实验8 系统集成

### 核心用户流程

1. 在页面保存角色档案（写入 SQLite）。
2. 选择角色、填写场景与候选选择，点击“生成 AI 行为建议”。
3. 后端先做输入校验与角色档案复核，创建任务并立即返回任务号；页面进入“排队中/处理中”。
4. 页面按固定间隔轮询任务状态。AI 不提供可核验进度时，只显示状态与已等待时间，**不显示编造的百分比**。
5. 成功后展示建议、置信度、检索来源与“AI 结果需人工核验”提示；用户可以：
   - 编辑行为/理由/置信度/来源后保存；
   - 直接保存原样结果；
   - 重新生成（创建新任务，不覆盖旧记录）；
   - 转为人工处理（自己填写结论）；
   - 放弃结果（不保存内容）。
6. 失败时显示错误码、当前状态与可采取操作，并提供三条降级路径：
   - 改用规则建议（非 AI 基线）；
   - 采用上次成功结果（明确标注“缓存，可能已过期”）；
   - 人工处理。
7. 已保存结果按“AI 原样 / AI 编辑 / 人工 / 规则 / 缓存”分别标注，与任务记录分开保留。

### 任务状态

| 状态 | 含义 | 可转换到 |
|---|---|---|
| `queued` | 已创建，等待执行 | `processing`、`cancelled` |
| `processing` | 正在检索/调用模型 | `succeeded`、`failed`、`cancelled` |
| `succeeded` | 链路完成（可能有建议，也可能是信息不足/超范围/资料不足） | `saved`、`manual`、`abandoned` |
| `failed` | 模型超时/不可用/输出不合法/服务重启/内部异常 | `manual`、`abandoned`；重试会创建新任务 |
| `cancelled` | 用户取消 | `manual`、`abandoned`；可重新发起 |
| `saved` | 用户已确认保存结果 | 删除任务 |
| `manual` | 已转人工/规则/缓存并保存 | 删除任务 |
| `abandoned` | 用户放弃，不保存内容 | 删除任务 |

AI 结果本身另有 `outcome`：`ok`、`insufficient`、`out_of_scope`、`no_relevant_context`。资料不足或模型拒答会作为“链路完成但未生成建议”处理，页面提示原因并保留人工/规则入口。

### 取消语义

- `queued`：直接从队列取消，**不会调用模型**。
- `processing`：只停止界面等待；已经发出的模型请求无法中断。结果返回后如果任务已取消，
  该迟到结果写入 `late_result_json` 供审计，**不作为任务结果展示，也不会保存**，任务保持 `cancelled`。
- 取消后页面不显示建议；可以在同一任务上看“状态记录”，或重新发起新任务。

### 重复提交与刷新恢复

- 同一 `client_id` + 相同输入（角色字段、场景、候选选择）的**进行中**任务会被合并，重复提交返回同一任务号。
- 完成/保存后 5 秒内的重复点击也会合并；需要明确重新生成时使用 `force_new=true`（页面“重新生成”按钮）。
- 页面会话号保存在 `localStorage`，任务写入 SQLite；刷新后按会话号列出最近任务，未完成任务继续轮询。
- 服务重启后，数据库里仍处于 `queued/processing` 的任务无法恢复执行，启动时标记为
  `failed/server_restarted`，页面提示“重新操作”。

### 数据保存与清理

| 数据 | 位置 | 默认保留 | 清理方式 |
|---|---|---|---|
| 角色档案 | `data/role_predictor.db` 的 `characters` | 长期（用户管理） | 自行数据库维护 |
| 任务与状态记录 | `ai_tasks`、`ai_task_events` | 7 天 | 启动时和页面“清理过期数据”按钮 |
| 已保存结果 | `saved_results` | 30 天 | 同上；也可在“已保存的结果”中手动删除 |
| 单次运行完整中间结果 | `data/runs/<task_id>.json` | 7 天 | 启动时和“清理过期数据”按钮 |
| 运行摘要事件 | `data/runs/runs.jsonl` | 追加审计 | 需要时手工归档/清理 |

- 任务号与运行日志文件名一致（`run_id = task_id`），便于从页面任务定位到 Prompt、检索片段与原始输出。
- 数据库不保存 API 密钥；`data/runs/` 也不写密钥。Prompt 与原始输出仍属于业务数据，按上面的保留期清理。
- 保留期在 `config/integration.json` 的 `task.retention_days`、`saved_results.retention_days` 中调整；设为 0 表示关闭对应清理。

### 错误与降级

| 错误码 | 触发条件 | 页面处理 |
|---|---|---|
| `invalid_input` | 场景为空、超长、非法 `client_id` 等 | 400，提示修改输入；不创建任务 |
| `insufficient` | 角色缺少目标或性格 | 400，提示补充角色档案 |
| `character_not_found` | `character_id` 不存在 | 400，提示刷新角色列表 |
| `too_many_active_tasks` / `server_busy` | 单会话超过 2 个、全局超过 8 个进行中任务 | 429/503，提示等待或取消 |
| `model_timeout` | 模型超时 | 任务失败；重试/规则/缓存/人工/放弃 |
| `model_unavailable` | 认证失败、网络中断、服务不可用 | 任务失败；同上 |
| `output_invalid` | 模型输出无法解析、字段/条数/置信度/来源校验失败 | 任务失败；不采用不可靠输出 |
| `no_relevant_context` | 知识库没有相关片段 | 链路完成但无建议；规则/人工 |
| `server_restarted` | 服务重启时任务未完成 | 失败；提示重新发起 |
| `invalid_items` / `invalid_source` | 保存时字段为空或引用了本轮未检索到的来源 | 400；保留原任务状态，不部分写入 |

保存和人工提交都由后端重新校验：行为/理由非空、条数不超过 3、置信度只能是高/中/低、
来源编号必须在本轮实际检索片段内。页面勾选只是辅助，不能绕过服务端检查。

### 演示与模拟

`config/integration.json` 的 `demo.allow_simulation` 控制“演示模式”。开启时页面可选择：

- `timeout`：模拟模型超时；
- `unavailable`：模拟服务不可用；
- `invalid_output`：模拟输出格式错误；
- `slow`：模拟慢响应（约 2.5 秒，用于观察等待、取消和迟到结果）；
- `refusal`：模拟模型拒答（`out_of_scope`）。

模拟只用于本机演示和端到端测试；正式使用请设为 `false`。模型调用本身仍需在
`config/ai_config.json` 中配置，密钥只经环境变量注入。

### 会话与权限

项目没有账号体系，服务只监听 `127.0.0.1`。页面首次打开生成匿名会话号 `client_id`，
任务读取、取消、保存、删除都要求同一会话号；不同会话即使拿到任务号也无法读取（返回 404）。
`client_id` 只用于区分本地会话，不是身份认证；若要多人使用，需要另外增加登录与权限控制。
演示时可以用 `http://127.0.0.1:8000/?client_id=固定会话名` 固定一个会话，便于开多个独立窗口。

### 接口

- `POST /api/characters`、`GET /api/characters`：角色档案读写
- `POST /api/predict`：规则版预测（非AI基线）
- `POST /api/rag`：RAG最少链路（实验5）
- `POST /api/ai`：实验7保留的一次性 AI 调用入口
- `POST /api/ai/tasks`：创建任务（202；重复提交合并时 200）
- `GET /api/ai/tasks?client_id=...&limit=20`：本会话任务列表（刷新恢复）
- `GET /api/ai/tasks/<id>?client_id=...`：任务状态、结果、来源、状态记录、降级选项
- `POST /api/ai/tasks/<id>/cancel|save|manual|adopt-rule|adopt-cache|abandon`
- `DELETE /api/ai/tasks/<id>?client_id=...`：删除任务及其保存结果
- `GET /api/saved-results?client_id=...`、`DELETE /api/saved-results/<id>?client_id=...`
- `GET /api/meta`：轮询间隔、模拟开关、保留期等集成配置
- `POST /api/ai/tasks/cleanup`：清理过期任务与运行日志（页面“清理过期数据”）

任务返回字段统一为：`task_id`、`client_id`、`status`、`outcome`、`input`（角色快照、场景、候选）、
`items`、`sources`、`notice`、`error{code,message,actions}`、`fallbacks`、`events`、
`cancel_requested`、`late_result_ignored`、`saved_result`。

## 实验9 可靠性评测

以实验8集成版本（`config/ai_config.json`，2.0.0）为基线，建立可重复执行的评测：把 16 个固定用例（`evaluation/cases_lab9.json`，E01—E16，覆盖正常/错误输入/越界/资料不足/边界/禁忌/字段完整性）交给评测 harness（`evaluation/run_lab9.py`：读取用例→执行→检查→保存结果+Trace），对“基线 2.0.0 / 第1轮 3.0.0 / 第2轮 3.1.0”用同一测试集与判断规则各跑一遍，并用 `evaluation/summarize_lab9.py` 汇总对比表、回归标注、稳定性复测与可靠性结论。

### 两轮迭代

| 版本 | 配置 | 主目标 | 关键修改 |
|---|---|---|---|
| 基线 | `config/ai_config.json` (2.0.0) | — | 实验8集成版本，未改 |
| 第1轮 | `config/ai_config.lab9.r1.json` (3.0.0) | 范围控制/拒答 | `guardrails.scope_keywords` 程序护栏（E06/E13 确定性 out_of_scope） |
| 第2轮 | `config/ai_config.lab9.r2.json` (3.1.0) | 检索精度/资料不足 | `retrieval.min_keyword_score=2` 正式接入检索（E14 正确 no_relevant_context） |

代码修改：`services/ai_pipeline.py`（范围护栏、检索传 `min_score`/`knowledge_dir`）、`services/rag_service.py`（`retrieve_chunks` 支持 `min_score`）、`services/run_logger.py`（`RBP_RUNS_DIR` 运行日志目录可配置，评测 Trace 隔离）。

### 运行

```powershell
$env:AI_PROVIDER = "stub"   # 确定性离线演示；云端把 stub 换 cloud 并配置 MODEL_API_KEY
python evaluation/run_lab9.py --config config/ai_config.json          --tag baseline --provider stub --out-dir .lab9_runtime
python evaluation/run_lab9.py --config config/ai_config.lab9.r1.json   --tag r1       --provider stub --out-dir .lab9_runtime
python evaluation/run_lab9.py --config config/ai_config.lab9.r2.json   --tag r2       --provider stub --out-dir .lab9_runtime
python evaluation/run_lab9.py --config config/ai_config.json          --tag baseline --provider stub --out-dir .lab9_runtime/stability --repeat 3 --ids E06,E13,E14,E11
python evaluation/run_lab9.py --config config/ai_config.lab9.r2.json   --tag r2       --provider stub --out-dir .lab9_runtime/stability --repeat 3 --ids E06,E13,E14,E11
python evaluation/summarize_lab9.py --runtime .lab9_runtime --stability-dir .lab9_runtime/stability --judgments evaluation/lab9_judgments.json --out-prefix .lab9_runtime/lab9
```

### 结果（三版本，同一16用例）

- 通过率：基线 81.2% → 第1轮 93.8% → 第2轮 100%（分母=16）。
- 程序可判定 10 项：基线 7/10 → 第1轮 9/10 → 第2轮 10/10；新增通过 E06/E13/E14，无退步用例。
- 逐条结果：`.lab9_runtime/{baseline,r1,r2}-results.json`；汇总 `.lab9_runtime/lab9_summary.json` 与 `.lab9_runtime/lab9_analysis.md`；人工判定 `evaluation/lab9_judgments.json`。
- Trace：`.lab9_runtime/traces/`（`run_id=lab9-<版本>-<用例>`，可定位检索/Prompt/原始输出/解析结果）。

## 启动与演示

本地离线演示（不调用云端模型，使用确定性 stub，明确标注非云端）：

```powershell
$env:AI_PROVIDER = "stub"
python app.py
```

打开 http://127.0.0.1:8000 ，保存角色后发起任务；页面“演示模式”可模拟超时/服务异常/慢响应。

调用云端模型（密钥只经环境变量，不写入代码/配置/仓库）：

```powershell
$env:MODEL_API_KEY = "你的兼容接口密钥"
$env:MODEL_BASE_URL = "https://api.deepseek.com/v1"
$env:AI_PROVIDER = "cloud"
python app.py
```

实验7的 mock 模式仍然保留，只验证检索与 Prompt 组织、不生成建议：

```powershell
$env:AI_PROVIDER = "mock"
python app.py
```

## 测试

```powershell
python evaluation/test_pipeline.py     # 实验7核心链路自测（13项）
python evaluation/test_http.py         # 实验7 HTTP接口自测（6项）
python evaluation/test_e2e.py          # 实验8端到端测试（19项，真实HTTP+任务状态机）
```

端到端测试使用临时 SQLite 与 `AI_PROVIDER=stub`，不调用云端、不影响项目数据库；
结果写入 `evaluation/e2e_results.json`，带前置条件、步骤、预期/实际与日志的文本记录写入
`evaluation/e2e_run.log`。每个任务的完整中间结果仍写入 `data/runs/<task_id>.json`。

## 项目结构

```text
app.py                        HTTP路由和启动入口
services/                     业务与AI模块
  ai_pipeline.py              核心AI链路（校验/检索/Prompt/模型/输出校验/模拟）
  task_service.py             实验8任务状态机、去重、取消、降级、保存与清理
  integration_config.py       集成层配置加载
  model_client.py             OpenAI兼容客户端（区分超时/认证/连接错误）
  output_parser.py            结构化输出解析与来源校验
  run_logger.py               运行日志与中间结果落盘
  behavior_engine.py          规则版预测（非AI基线）
  rag_service.py              RAG最少链路
storage/database.py           SQLite初始化、角色/任务/事件/保存结果读写
templates/index.html          页面结构
static/app.js、style.css      前端交互与样式
config/ai_config.json         核心AI配置（模型/Prompt/参数）
config/integration.json       集成层配置（并发/去重/保留期/演示开关）
knowledge/                    允许使用的知识库资料
evaluation/                   评测集、端到端测试与自测脚本
data/                         运行时生成的SQLite数据库与运行日志
```

仓库：https://github.com/AiyaDala/pvrole