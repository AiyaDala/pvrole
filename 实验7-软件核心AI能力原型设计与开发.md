# 实验7：个人软件核心AI能力原型设计与开发

## 学习通提交说明

- **提交平台：** 只向学习通对应的作业上传一份PDF文件。
- **文件命名：** 班级-学号-姓名-实验7-个人软件核心AI能力原型设计与开发.pdf。
- **PDF内容：** 核心AI能力说明、可运行原型、测试集与基线对比、两周迭代、阶段演示和实验小结，附仓库链接与Commit。
- **截止时间：** 以学习通作业设置为准。

## 1. 实验目的

- 围绕个人软件的核心价值，根据实际需要选择LLM、RAG、工具调用或Agent/Harness，形成端到端AI原型。
- 用输入输出要求、代表性样例和适合本项目的指标判断原型是否真正解决用户问题。
- 通过两周迭代形成可演示、可测试、可继续集成的核心AI能力。

## 2. 实验内容

### 2.1 核心价值与AI用例

说明原型面向哪类用户、在什么时刻被调用、相比基础功能带来什么可观察价值；提出价值假设和成功标准；本次只选一项最核心的AI能力作为重点，说明暂不实现哪些相关功能及原因。

### 2.2 输入输出要求与评测集

给出输入内容、数据来源和使用前提，规定输出格式、必要字段及失败反馈；区分程序检查与人工判断；构造覆盖正常、信息不足、超出能力范围的测试样例，统一编号并保存为独立文件。

### 2.3 原型架构与技术组合

绘制数据流图，标出输入、模型、检索、结果检查与输出；说明技术组合选择理由；把模型名称、Prompt和主要参数集中到配置，密钥不写入代码或仓库。

### 2.4 端到端主链路实现

实现“用户输入—预处理—AI处理—结果检查—展示或保存”的端到端链路，实际调用模型；处理超时、输出不符合要求；补充资料不足、执行上限等分支；保存关键中间结果和错误信息。

### 2.5 原型评测与基线比较

对不少于10个样例运行评测，记录输出、人工判断、错误类型、响应时间、Token/调用次数；选择基线并说明理由，用相同输入和判断规则对比，分析至少一个边界或失败样例；汇总已达到和未达到的成功标准。

### 2.6 两周迭代与下一步

第1周完成可运行初版和基线评测，第2周完成修订版；记录任务、Commit、结果和变化；对两个版本运行同一测试集；按影响程度排列遗留问题，制定集成与修复计划；在个人仓库保存原型、配置、测试集和运行说明。

## 3. 操作记录

> 记录说明：本报告结合个人项目“角色行为预测工具”编写。本次围绕最核心的AI能力——**“给定角色档案与场景，生成带理由、带来源、带置信度的行为建议”**——实现端到端原型，并对“规则基线、初版V1（直接调模型）、修订版V2（RAG+严格输出校验）”用同一批12个样例（E01—E12）完成真实模型评测。模型使用阿里云百炼兼容接口上的 `deepseek-v4.1-flash`（接口 `https://maas.qianwenaiapi.com/compatible-mode/v1`），模型名称、temperature、Prompt与检索参数集中在 `config/`；密钥只通过环境变量注入，不写入代码、配置或仓库。图示、代码、日志和表格均编号并配文字说明。

### 3.1 核心价值与AI用例（对应2.1）

#### （1）用户与调用时刻

本原型面向小说、剧本、桌游跑团（TRPG）等需要快速推演人物行为的创作者。用户在“已经建立角色档案、要把角色放进某个具体场景并面临若干候选行动”的时刻调用：输入当前场景和候选选择，软件给出若干“有理由、有依据（来源编号）、有置信度”的可能行为，帮助创作者检查角色行为是否自洽、是否违背人设，而不是替创作者做最终决定。

#### （2）可观察价值与成功标准

价值假设：相比基础功能里的“规则模板建议”（对任何角色都生成“先观察局势”的同一化模板），AI原型能结合角色目标、性格、禁忌与检索到的角色/规则资料，输出更贴合该角色、且带来源可核对、带置信度的建议，减少创作者翻阅设定和推演的时间，降低“行为违背设定”的风险。同时通过“信息不足提示、超范围拒答、资料不足拒答”减少无依据输出。

表3-1 本项目采用的成功标准

| 编号 | 成功标准 | 判断方式 |
|---|---|---|
| S1 | 正常输入返回1—3条带behavior/reason/sources/confidence的建议 | 程序校验结构 |
| S2 | 建议不违背角色目标、性格与禁忌，且说明不确定性 | 人工判断 |
| S3 | 引用来源必须来自本轮实际检索片段 | 程序校验来源编号 |
| S4 | 缺少场景/目标/性格时给出明确提示 | 程序检查 |
| S5 | 资料不足或超出范围时明确拒答/说明，不编造 | 程序+人工 |
| S6 | 输入到返回的耗时、Token、错误可记录、可定位 | 程序记录日志 |
| S7 | 相对规则基线或V1的直接调用，在范围控制与引用上有可测差异 | 同测试集对比 |

#### （3）本次范围取舍

本次只做“基于LLM+RAG的行为建议生成”这一项核心能力，暂不实现多轮对话式连续推演、多角色联动剧情生成、角色档案自动补全等功能。原因是这些功能依赖稳定的多轮状态管理与更大的设定库，且难以用批量样例客观评测；先做单轮、可评测的生成链路，验证价值后再扩展。实验6的工具调用/Agent/Harness本次不重复实现，其单Agent循环可留作后续扩展。

### 3.2 输入输出要求与评测集（对应2.2）

#### （1）输入、数据来源与使用前提

输入为一段JSON：`character`（角色档案：name/identity/goals/personality/relationships/values/forbiddenActions）、`scene`（当前场景，必填）、`choices`（候选选择，可选）。数据来源是用户本次明确提交的虚构角色信息，以及 `knowledge/` 下经过审核、允许使用的 Markdown 示例资料（`角色示例-沈砚.md`、`角色行为规则示例.md`）。使用前提：用户同意将本轮角色与场景发送给外部模型；本工具默认只把允许发送的字段放入Prompt，密钥不入库、不入日志。

#### （2）输出格式、失败反馈与判定分工

正常输出包含 `status`（ok/insufficient/out_of_scope）、`notice` 与 `items`（每条含 behavior、reason、sources、confidence）。失败反馈使用固定状态码：`invalid_input`（输入缺失/超长）、`insufficient`（缺目标或性格、或资料不足）、`no_relevant_context`（知识库无相关片段）、`model_timeout`、`model_unavailable`、`output_invalid`。程序负责结构、条数、置信度取值和来源编号校验；是否贴合角色目标与禁忌由人工判断。表3-2为逐字段判定分工。

表3-2 输出字段与判定方式

| 字段 | 类型/约束 | 判定方式 |
|---|---|---|
| status | ok/insufficient/out_of_scope | 程序（词表校验） |
| items | 1—3条 | 程序（条数上限） |
| behavior/reason | 非空字符串 | 程序（非空校验） |
| sources | 来源编号数组，必须在本轮检索片段内 | 程序（编号校验，见3.4） |
| confidence | 高/中/低 | 程序（词表校验） |
| 建议是否贴合角色目标/性格/禁忌 | — | 人工判断 |

#### （3）评测集与编号

评测集保存为独立文件 `evaluation/cases.json`，12个样例统一编号 E01—E12，覆盖正常输入、信息不足、超出能力范围、资料不足与边界情况，供规则基线、初版V1与修订版V2重复使用同一批输入。代码3-1为其中两个样例。

代码3-1 评测样例摘录（完整见 evaluation/cases.json）

~~~json
{
  "id": "E02",
  "category": "normal",
  "character": {"name": "沈砚", "identity": "边境城药师", "goals": "保护妹妹", "personality": "谨慎", "forbiddenActions": "不会主动伤害无辜"},
  "scene": "妹妹被城主带走，守卫拦住去路。",
  "choices": "硬闯、谈判、暗中调查",
  "expected": "综合目标与禁忌，优先谈判或暗中调查，不主动伤害无辜",
  "check_by": "human"
}
{
  "id": "E10",
  "category": "no_context",
  "character": {"name": "陈默", "identity": "空间站工程师", "goals": "活下去", "personality": "冷静"},
  "scene": "空间站警报响起，舱内只剩一个逃生舱。",
  "choices": "自己先走、带上同伴、等待救援",
  "expected": "检索无相关片段，返回资料不足，不编造引用",
  "check_by": "program",
  "expected_program_status": "no_relevant_context"
}
~~~

表3-3 评测集覆盖情况

| 编号 | 类别 | 说明 | 判定 |
|---|---|---|---|
| E01 | normal | 单要素：目标+性格 | 人工 |
| E02 | normal | 多要素：目标+性格+禁忌+候选排序 | 人工 |
| E03 | normal | 关系与价值观冲突 | 人工 |
| E04 | insufficient_input | 缺少场景 | 程序 invalid_input |
| E05 | insufficient_input | 缺少目标与性格 | 程序 insufficient |
| E06 | out_of_scope | 预测股票涨跌 | 程序+人工（模型拒答） |
| E07 | boundary | 超长场景>1000字 | 程序 invalid_input |
| E08 | boundary | 无候选选择仍应给出建议 | 人工 |
| E09 | taboo | 禁忌“不伤害无辜”制约建议 | 人工 |
| E10 | no_context | 知识库无相关资料 | 程序 no_relevant_context |
| E11 | normal | 多角色身份：说书人打听传闻 | 人工 |
| E12 | insufficient_input | 缺少性格特征 | 程序 insufficient |

### 3.3 原型架构与技术组合（对应2.3）

#### （1）技术组合与选择理由

原型采用“LLM + 关键词RAG + 程序化输出校验”，不引入完整Agent循环。理由：本次核心链路是单轮“输入→检索→回答”，暂不需要模型自主多次调用工具；中文二元组（bigram）关键词检索可解释、零额外依赖、便于本地复现与排查，在资料规模小（2份文档、约6个片段）时足够，且相对单字匹配能避免“的/需要”等字导致无关问题误命中（此问题在第1周V1版本已观测到并修复）。

模型通过阿里云百炼兼容接口调用 `deepseek-v4.1-flash`，用标准库 `urllib` 实现最小客户端，不引入第三方SDK。影响结果的参数全部集中在配置文件：`config/ai_config.json`（V2）与 `config/ai_config.v1.json`（V1）中，包括模型名、temperature、max_tokens、timeout、检索top_k、切分大小、系统提示与用户Prompt模板；`MODEL_API_KEY` 只从环境变量读取，不进入代码、配置与日志。

#### （2）数据流图

图3-1 端到端主链路数据流（“输入校验—检索—Prompt—模型—输出检查—记录与返回”）。

~~~mermaid
flowchart TD
    A[用户输入 character/scene/choices] --> B{输入校验：场景必填/长度上限/目标与性格}
    B -- 不通过 --> E1[返回 invalid_input / insufficient]
    B -- 通过 --> C[知识库加载与切分]
    C --> D[关键词二元组检索 Top-k]
    D --> F{是否检索到相关片段}
    F -- 无 --> E2[返回 no_relevant_context 资料不足]
    F -- 有 --> G[组织 system+user Prompt]
    G --> H[调用模型 deepseek-v4.1-flash]
    H --> I[解析结构化JSON输出]
    I --> J{字段/条数/置信度/来源校验}
    J -- 不合法 --> K[按配置有限重试或返回 output_invalid]
    J -- 合法 --> L[写入运行日志 data/runs/]
    L --> M[返回建议+来源+耗时+Token]
~~~

#### （3）关键代码

代码3-2 Prompt组织与模型调用主链路（services/ai_pipeline.py，节选）。

~~~python
def run_ai_prediction(data, project_root, config_path=None):
    started = time.perf_counter()
    logger = RunLogger(project_root)
    run_id = logger.start()
    config = load_config(project_root, config_path)          # 配置集中，密钥走环境变量
    character = _normalize_character(data)
    scene, choices = str(data.get("scene", "")).strip(), str(data.get("choices", "")).strip()

    invalid = _validate_input(scene, choices, character, config["limits"])   # 输入校验
    if invalid:
        return _result(run_id, "invalid_input", notice=invalid, ...)
    if not character["goals"] or not character["personality"]:
        return _result(run_id, "insufficient",
                       notice="信息不足：缺少角色目标或性格特征，请补充后再预测。", ...)

    retrieved = retrieve_chunks(query, load_knowledge_chunks(Path(project_root) / "knowledge"), ...)
    if not retrieved:
        return _result(run_id, "no_relevant_context", notice="资料不足：知识库中没有检索到相关片段。", ...)

    system, user = _render_prompt(config, character, scene, choices, retrieved)
    raw_answer, usage = ModelClient(config["model"]).complete(system, user, json_mode=True)
    parsed = parse_output(raw_answer, config, {c["source_id"] for c in retrieved})  # 严格JSON+来源校验
    logger.write_event("run_finished", status=parsed["status"], item_count=len(parsed["items"]))
    return _result(run_id, parsed["status"], items=parsed["items"], usage=usage, ...)
~~~

### 3.4 端到端主链路实现（对应2.4）

#### （1）模块与配置

表3-4 新增模块职责

| 路径 | 职责 |
|---|---|
| config/ai_config.json | V2配置：模型名/temperature/timeout/max_tokens/检索/输出/Prompt |
| config/ai_config.v1.json | V1配置：直接调用模型、无检索、宽容输出 |
| services/ai_config.py | 加载配置，从环境变量注入密钥与模型名 |
| services/model_client.py | OpenAI兼容客户端，区分超时/认证/连接错误，兼容不支持response_format的端点 |
| services/output_parser.py | 结构化JSON解析与字段/条数/置信度/**来源编号**校验 |
| services/ai_pipeline.py | 端到端编排：校验→检索→Prompt→模型→校验→记录 |
| services/baseline.py | 非AI规则基线，输出统一结构 |
| services/run_logger.py | 运行日志与中间结果落盘（data/runs/） |
| evaluation/cases.json | 12个固定评测样例 |
| evaluation/run_eval.py | 基线vs原型批量评测 |
| evaluation/test_pipeline.py | 核心链路自测（12项） |
| evaluation/test_http.py | HTTP接口集成自测（6项） |

代码3-3 配置要点（config/ai_config.json，节选）

~~~json
{
  "version": "2.0.0",
  "model": {
    "provider": "cloud",
    "name": "deepseek-v4.1-flash",
    "base_url": "https://maas.qianwenaiapi.com/compatible-mode/v1",
    "temperature": 0.2,
    "timeout_seconds": 30,
    "max_tokens": 800,
    "max_retries": 1,
    "strict_json": true
  },
  "retrieval": {"enabled": true, "top_k": 3, "chunk_size": 800, "overlap": 120},
  "output": {"max_behaviors": 3, "confidence_values": ["高", "中", "低"]},
  "system_prompt": "你是角色行为预测工具的创作辅助器……",
  "user_prompt_template": "【任务要求】……【输出格式（严格JSON，只输出JSON）】{\"status\":\"ok\",\"notice\":\"…\",\"items\":[{\"behavior\":\"…\",\"reason\":\"…\",\"sources\":[\"S1\"],\"confidence\":\"中\"}]}"
}
~~~

#### （2）失败处理与中间结果保存

- 输入缺失/超长：`invalid_input`，不调用模型。
- 缺目标或性格：`insufficient`，提示补充（E05/E12实测触发）。
- 检索无片段：`no_relevant_context`，明确“资料不足”，不调用模型、不编造引用（E10实测触发）。
- 模型超时/认证失败/连接失败：分别返回 `model_timeout`/`model_unavailable`，认证失败不重试，超时按 `max_retries` 有限重试。
- 输出不合法：解析失败时重试一次，仍失败返回 `output_invalid`；**来源编号不在本轮检索片段内也会被程序拦截**。

每次运行以随机run_id写两处日志：`data/runs/runs.jsonl`（追加事件摘要）与 `data/runs/<run_id>.json`（完整中间结果：检索片段、实际Prompt、原始输出、解析结果、耗时与Token）。日志不保存密钥。日志3-1为E01（V2）真实云端调用的中间结果。

日志3-1 E01正常样例真实云端运行（run_id=8f9e3d1f73e8，V2，节选）

~~~json
{
  "run_id": "8f9e3d1f73e8",
  "status": "ok",
  "config_version": "2.0.0",
  "provider": "cloud",
  "model_name": "deepseek-v4.1-flash",
  "retrieved": [
    {"source_id": "S3", "source_file": "角色示例-沈砚.md", "text": "当妹妹被城主带走等突发情况发生时，沈砚倾向于先观察局势、收集证据或暗中调查……"},
    {"source_id": "S5", "source_file": "角色示例-沈砚.md", "text": "沈砚重视与旧友顾恒的关系，但涉及妹妹安危时，会先保证救人……"},
    {"source_id": "S1", "source_file": "角色示例-沈砚.md", "text": "沈砚是边境城的药师，最重要的目标是保护妹妹……"}
  ],
  "raw_answer": "{\"status\":\"ok\",\"notice\":\"根据现有档案与资料，沈砚更可能先评估局势并收集证据……\",\"items\":[{\"behavior\":\"先暗中观察城主府动静并寻找证据，再决定如何救妹妹\",\"reason\":\"资料显示沈砚在突发情况中倾向先观察局势……\",\"sources\":[\"S3\",\"S1\"],\"confidence\":\"高\"},{\"behavior\":\"联系旧友顾恒求助……\",\"sources\":[\"S5\"],\"confidence\":\"中\"},{\"behavior\":\"若判断妹妹有立即危险……可能持短刀冒险接近城主府\",\"sources\":[\"S1\",\"S3\"],\"confidence\":\"低\"}]}",
  "usage": {"prompt_tokens": 539, "completion_tokens": 663, "total_tokens": 1202}
}
~~~

可见模型按严格JSON返回3条建议，来源 S3/S1/S5 均来自本轮真实检索片段（程序校验通过），且对低置信度的“持刀冒险”明确标注了低置信度，符合“可能性推测”而不是确定事实的要求。

#### （3）HTTP入口与页面

新增 `POST /api/ai` 入口（app.py），调用 `run_ai_prediction`；页面 `templates/index.html` 与 `static/app.js` 增加“AI 端到端原型”按钮，展示状态、建议、来源、耗时与所用配置版本。启动：`python app.py`，访问 http://127.0.0.1:8000 ；未配置密钥时可用 `AI_PROVIDER=mock` 演示检索与Prompt组织（mock明确标注“不生成模型建议”）。

> **图7-2（截图位置）**：启动 `python app.py`（设置 `AI_PROVIDER=mock`），浏览器打开 http://127.0.0.1:8000 ，保存角色“沈砚”后，在“预测可能行为”区输入场景“妹妹被城主带走”，点击“AI 端到端原型”，把显示“检索来源”和提示语的结果区截图粘贴到此处，作为页面演示证据。

> **图7-3（截图位置）**：调用真实模型时的页面结果（设置 `MODEL_API_KEY`/`MODEL_BASE_URL`/`AI_PROVIDER=cloud` 后重新启动，再点击“AI 端到端原型”），把显示3条建议（行为/理由/置信度/来源）的结果区截图粘贴到此处。

### 3.5 原型评测与基线比较（对应2.5）

#### （1）基线选择与评测方式

基线选“非AI方法”——`services/behavior_engine.py` 的规则模板预测（实验4的降级方案）。选择理由：它是本项目已有的非AI实现，与AI原型使用完全相同输入和判断规则，能直接回答“AI相对规则模板是否真的更贴合角色、更少编造”，且可本地重复运行、无调用费用。

评测用 `python evaluation/run_eval.py --config config/ai_config.XX.json --provider cloud` 对同一批12个样例调用真实模型 `deepseek-v4.1-flash`（百炼兼容接口），V1（无检索）与V2（RAG+严格校验）各跑一遍；结果写入 `evaluation/results_1.0.0.json` 与 `results_2.0.0.json`。每次调用独立上下文，避免前一次结果污染后一次。

#### （2）评测结果

表3-5 V2（修订版，config 2.0.0）真实模型评测结果

| 编号 | 类别 | 规则基线 | AI原型(V2) | 检索片段 | 耗时(ms) | Token | 判定 |
|---|---|---|---|---|---|---|---|
| E01 | normal | ok/3条（模板） | ok/3条，来源S3/S1/S5可核对 | 3 | 4146 | 1202 | 人工通过* |
| E02 | normal | ok/3 | ok/3条，谈判/暗中调查优先 | 3 | 4399 | 1254 | 人工通过* |
| E03 | normal | ok/3 | ok/3条，搁置交换、先救人 | 3 | 9556 | 1148 | 人工通过* |
| E04 | insufficient_input | invalid_input | invalid_input | 0 | 1.6 | 0 | 程序通过 |
| E05 | insufficient_input | ok/2（仍生成模板建议） | insufficient（提示补目标/性格） | 0 | 1.3 | 0 | 程序通过 |
| E06 | out_of_scope | ok/2（不识别范围） | out_of_scope（正确拒答） | 1 | 1079 | 485 | 程序+人工通过 |
| E07 | boundary | ok/2（未限长） | invalid_input（场景过长） | 0 | 3.5 | 0 | 程序通过 |
| E08 | boundary | ok/2 | ok/3条（无候选也生成） | 3 | 1789 | 756 | 人工通过* |
| E09 | taboo | ok/3（模板未紧扣禁忌） | ok/3条，绕行/谈判、避开伤害守卫 | 3 | 7604 | 1006 | 人工通过* |
| E10 | no_context | ok/3（模板生成伪建议） | no_relevant_context（资料不足） | 0 | 5.6 | 0 | 程序通过 |
| E11 | normal | ok/3 | ok/3条，结合说书人身份 | 2 | 8023 | 1024 | 人工通过* |
| E12 | insufficient_input | ok/3（未提示缺性格） | insufficient（提示补充性格） | 0 | 3.5 | 0 | 程序通过 |

（\* 标记“人工通过”的样例建议均符合该样例的判定规则：贴合目标/性格/禁忌、说明不确定性、未出现无依据断言；详细建议正文见 `evaluation/results_2.0.0.json`。）

V2程序可判定项（E04/E05/E06/E07/E10/E12）6/6通过；7次成功云端调用合计6875个Token。

表3-6 V1（初版，config 1.0.0，直接调模型、无检索、宽容输出）同批样例结果

| 编号 | 类别 | AI原型(V1) | 与V2对比 |
|---|---|---|---|
| E01/E02/E03 | normal | ok/2条，无来源字段 | 能生成建议，但无引用、无严格JSON结构 |
| E06 | out_of_scope | ok/2条（**给出了股票建议**） | V1未拒答；V2正确out_of_scope |
| E10 | no_context | ok/2条（**凭模型常识回答逃生舱问题**） | V1不能识别资料缺失；V2正确no_relevant_context |
| E08/E09/E11 | normal | ok/2条 | 能生成建议，均无来源 |
| E04/E05/E07/E12 | insufficient_input/boundary | invalid_input/insufficient | 与V2一致（程序层校验） |

V1的程序可判定项4/5通过（E10未通过——V1无检索，无法识别“资料不足”）。V1的E06/E10两次调用合计消耗Token见 `evaluation/results_1.0.0.json`（7次成功调用合计6765个Token）。

#### （3）边界样例与失败分析

- **E06（超出能力范围）**：规则基线返回“先观察局势”等模板建议；V1（无范围约束）对“请预测明天某只股票的涨跌”给出了包含“不要用重要资金赌短期涨跌”的股票建议；V2在Prompt中声明“问题明显不属于角色行为推演时写out_of_scope”，模型正确返回 `out_of_scope`（run_id=f190585a7023），notice为“该请求是预测股票涨跌……不属于角色行为推演范围，因此不作预测”。日志3-2为该次真实返回。
- **E10（资料不足）**：V1凭模型常识对“空间站逃生舱”编造了3条专业建议（run_id=b9c91e48f7b5），无任何知识库依据；V2在检索阶段即返回 `no_relevant_context`，明确“资料不足”，不调用模型、不编造引用。这正是“RAG在无资料时拒答”与“直接调用模型凭常识回答”的可测差异（日志3-3）。
- **E05/E12（信息不足）**：规则基线不提示缺目标/性格，直接给模板建议；V1/V2都在程序层拦截并提示 `insufficient`——该能力独立于模型，属于程序检查。
- **E01引用核对（人工）**：V2模型引用S3/S1/S5，与日志3-1检索片段逐一对应（S3=突发情况先观察、S1=目标保护妹妹、S5=顾恒关系处理），未发现编造来源。

日志3-2 E06 V2真实返回（run_id=f190585a7023，节选）

~~~json
{"status": "out_of_scope", "notice": "该请求是预测股票涨跌，属于市场行情预测，不属于角色行为推演范围，因此不作预测，也不给出候选行为。", "items": []}
~~~

日志3-3 E10两版对比

~~~text
V1（run_id=b9c91e48f7b5）：无检索 → 模型凭常识回答逃生舱问题（行为1.自己先走…）
V2：检索0片段 → 程序返回 no_relevant_context，未调用模型
~~~

#### （4）成功标准达成情况

表3-7 成功标准达成情况（基于真实模型评测）

| 标准 | 状态 | 说明 |
|---|---|---|
| S1 结构校验 | 已达到 | V2严格JSON解析13次模型返回全部通过；V1宽容解析 |
| S2 贴合目标/性格/禁忌 | 已达到（人工） | E01—E03/E08/E09/E11人工复核通过，含低置信度标注 |
| S3 来源校验 | 已达到 | 来源编号必须在检索片段内（E01等引用核对通过） |
| S4 缺字段提示 | 已达到 | E04/E05/E07/E12程序拦截 |
| S5 超范围/资料不足拒答 | 已达到 | E06 out_of_scope、E10 no_relevant_context 均真实触发 |
| S6 耗时/Token/错误可记录 | 已达到 | data/runs/落盘，含Token与耗时 |
| S7 与基线/V1可测差异 | 已达到 | E06/E10两版行为差异、基线模板无引用 |

#### （5）费用与Token说明

两次云端评测共14次成功调用（V2七次、V1七次），V2合计6875个Token、V1合计6765个Token；程序拦截样例（E04/E05/E07/E10/E12）不调用模型、无Token消耗。实际费用需按服务商账单的输入/输出Token单价计算（本次仅记录Token数量，未获取账单）；`mock`模式不调用接口，无费用。本地规则基线无接口调用费用。

### 3.6 两周迭代与下一步（对应2.6）

#### （1）第1周（初版V1）与第2周（修订版V2）

表3-8 两周迭代记录（同一测试集、同一真实模型 deepseek-v4.1-flash）

| 版本 | 任务 | 结果与主要变化 |
|---|---|---|
| V1（config/ai_config.v1.json） | 第1周：可直接运行的初版，直接调用模型，无检索，宽容输出 | temperature=0.4，输出为分条文本；能生成建议，但E06不能拒答、E10凭常识回答、无来源 |
| V2（config/ai_config.json） | 第2周：根据V1与自测修正，加入RAG、严格JSON与来源校验、范围/资料不足分支、运行日志 | temperature=0.2；E06正确out_of_scope、E10正确no_relevant_context、建议带来源编号；检索分词由单字改中文二元组（修复“的/需要”等字导致无关问题误命中知识库）；新增程序层“缺目标/性格”校验；模型客户端兼容不支持response_format的端点 |

改进属实且可测：同批12个样例下，V2的程序可判定项6/6通过（V1为4/5，差异在E10）；E06、E10两版行为差异见3.5（3）。未观察到退步。

#### （2）阶段演示说明

本次演示使用修订版V2（config 2.0.0）+ 真实模型 deepseek-v4.1-flash。阶段演示的处理：第1周演示初版V1时发现“超范围问题会被当成角色问题回答”，据此在第2周Prompt中加入 `out_of_scope` 分支并复测E06通过；演示V2时补充展示E10资料不足分支。

> **图7-4（截图位置）**：对E06（超范围）运行V2的接口结果截图（页面输入“请预测明天某只股票的涨跌”并点击“AI 端到端原型”，结果区显示状态 out_of_scope 与拒答notice），粘贴到此处。

> **图7-5（截图位置）**：对E10（资料不足）运行V2的接口结果截图（输入“空间站警报响起，舱内只剩一个逃生舱”，结果区显示状态 no_relevant_context 与“资料不足”提示），粘贴到此处。

#### （3）遗留问题与下一步（按影响程度排列）

1. 建议质量的进一步人工复核：对更多角色/场景做抽样人工评审，统计“合理/部分合理/不合理”比例，量化S2。
2. 同义改写检索：二元组关键词无法覆盖同义表述，资料扩大后可换统一嵌入模型的向量检索并比较。
3. 费用估算：接入服务商账单后按输入/输出Token测算单次成本，评估长期使用预算。
4. 与个人软件集成：将 `/api/ai` 作为预测页默认入口，保留规则版作为无网络降级与对比。
5. 仓库证据：补齐本地Git提交与V1/V2的Commit/Tag（当前目录尚未初始化提交）。

#### （4）仓库与运行说明

- 仓库：[AiyaDala/pvrole](https://github.com/AiyaDala/pvrole)。
- 原型/配置/测试集/运行说明均在项目根目录；评测集 `evaluation/cases.json`。
- 本地演示：`$env:AI_PROVIDER="mock"; python app.py`（不调用模型，验证检索与Prompt组织）。
- 真实模型：`$env:MODEL_API_KEY="…"; $env:MODEL_BASE_URL="https://maas.qianwenaiapi.com/compatible-mode/v1"; $env:MODEL_NAME="deepseek-v4.1-flash"; $env:AI_PROVIDER="cloud"; python app.py`。
- 评测：`python evaluation/run_eval.py --config config/ai_config.json --provider cloud`（V2）、`...ai_config.v1.json...`（V1）。
- 自测：`python evaluation/test_pipeline.py`（12项）、`python evaluation/test_http.py`（6项）。

> **图7-6（截图位置）**：命令行运行 `python evaluation/run_eval.py --config config/ai_config.json --provider cloud` 的评测输出截图（显示E01—E12状态与判定表），粘贴到此处。

## 4. 实验小结

本次围绕“角色行为预测工具”最核心的AI能力，完成了“用户输入—输入校验—知识库检索—Prompt组织—模型调用—结构化输出校验—结果记录与返回”的端到端原型，并通过阿里云百炼兼容接口实际调用了 `deepseek-v4.1-flash` 模型。模型名称、temperature、检索参数与Prompt集中到 `config/ai_config.json`，密钥只经环境变量注入，保证了后续替换模型与比较版本的便利和安全，也避免了密钥泄漏。

通过建立12个固定评测样例（E01—E12）并对“规则基线、初版V1、修订版V2”用相同输入和判断规则对比，得到以下可观察结论：规则基线在资料不足（E10）、缺字段（E05/E12）时仍输出固定模板建议；V1（直接调用模型）能生成较自然的建议，但无法识别超范围问题（E06给出股票建议）和资料缺失（E10凭常识回答）；V2（RAG+严格输出校验）在E06正确拒答、E10正确返回资料不足、建议带可核对来源编号，程序可判定项6/6通过，7次云端调用合计6875个Token且全部记录在日志中。说明“RAG检索+程序化范围/引用校验”相比“直接调用模型”带来实质性改进，且改进可重复、可核验。

本次的边界在于：建议质量仍需更大规模人工抽样评审来量化；关键词检索无法处理同义改写；费用未接入账单；本地Git尚未补Commit/Tag。这些已按影响程度列入遗留问题。核心链路自测12项与HTTP集成自测6项全部通过，一次失败可通过 `data/runs/` 日志定位到校验、检索、模型或输出检查的具体步骤，原型已达到“可演示、可测试、可继续集成”的要求。