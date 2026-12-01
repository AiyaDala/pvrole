# 实验9：Harness可靠性与迭代优化

## 学习通提交说明

- **提交平台：** 只向学习通对应的作业上传一份PDF文件。
- **文件命名：** 班级-学号-姓名-实验9-Harness可靠性与迭代优化.pdf。
- **PDF内容：** 评测、测试集、基线结果、两轮迭代、回归与稳定性检查、可靠性结论和实验小结，附仓库链接与Commit。
- **截止时间：** 以学习通作业设置为准。

## 1. 实验目的

- 建立可重复执行的评测，使用测试集和运行记录检查AI软件质量。
- 根据测试结果调整Prompt、上下文、检索、工具接口或控制逻辑，并比较版本变化。
- 通过回归与重复运行，说明当前软件的适用范围、稳定性和已知限制。

## 2. 实验内容

### 2.1 评测的质量目标与测试集

- 根据核心AI功能写出可检查的质量目标，例如输出字段齐全、回答包含指定要点、引用能够对应资料、错误输入得到明确提示。
- 在实验7、8的样例基础上整理不少于15个用例，覆盖正常、异常和边界情况，按“编号、类别、输入、前置条件、期望结果或判断规则”保存为JSON、CSV等文件。
- 对格式、数值和数据修改等结果编写检查代码，对开放式回答写明必须包含的要点或不应出现的内容，供人工判断。正确拒绝无效请求也可以判为通过。

### 2.2 评测与执行记录

- 编写评测脚本，通过函数或接口调用个人软件的实际AI功能，完成“读取用例—执行—检查—保存结果”，并提供完整运行代码。需要人工判断的结果预留填写位置，中断时注明未执行项。
- 为每个用例保存编号、任务编号、输入、输出、耗时、判断结果和错误信息等。使用检索或工具时补充相关记录，能够根据用例编号找到完整执行过程（Trace）。
- 完成人工/自动判断后，汇总通过、未通过和未执行的数量，以本轮测试集用例总数为分母计算通过率。统计平均响应时间并说明是否包含失败与超时样例。记录可获取的Token数或调用次数，收费接口补充费用。

### 2.3 基线运行与失败分类

- 以实验8的集成版本为起点，记录Commit、模型、Prompt、测试数据和主要参数，运行完整测试集，保存逐条结果与汇总表，作为优化前的基线。
- 在未通过或质量不足的用例后补充“期望与实际差异、可能出错环节、对应日志等”，检查输入、上下文、检索、模型、工具或结果检查等环节。
- 按出现次数和用户影响选择优先改进的问题，注明对应的用例编号。未发现失败时，可从回答完整性、使用体验或效率中确定改进目标。

### 2.4 优化假设与两轮迭代

- 第1周完成基线与第一轮修改，第2周完成第二轮修改和复测；每轮记录问题及用例编号、原因假设、具体修改、预期变化和实际结果，保留修改前后的代码或配置。
- 每轮围绕一个主要目标调整少量因素，例如在Prompt中补充信息不足时的处理、调整检索片段数量或增加输出校验。
- 使用同一测试集和判断规则运行两个修改版，分别保存结果，按用例编号形成“基线—第一轮—第二轮”对比表，说明通过情况、质量和耗时的变化。

### 2.5 回归与稳定性检查

- 每轮修改后重跑完整基线测试集，即回归测试。在2.4的对比表中标出新增通过、仍未通过和由通过变为未通过的用例，不能只复测改动涉及的样例。
- 写明测试前的数据初始化、任务状态恢复和上下文准备步骤，说明缓存是否启用，避免旧结果、历史消息或重复写入干扰比较。
- 选择少量关键或结果变化明显的样例，在基线和最终修改版中分别至少运行3次，记录每次的通过情况、关键结果和耗时。

### 2.6 可靠性结论

- 对照2.1的质量目标，用表格列出判断条件、测试证据和是否达到要求，注明支持结论的用例编号。未达到的写明影响、处理方式和后续计划。
- 在远程代码仓库保存评测脚本、测试集、配置样例、三个版本的结果及运行说明。

## 3. 操作记录

> 记录说明：本报告基于个人项目“角色行为预测工具”完成。实验9以**实验8的集成版本（`config/ai_config.json`，配置版本2.0.0）为基线**，围绕核心AI功能“给定角色档案与场景，生成带理由、带来源、带置信度的行为建议”建立可重复执行的评测：把实验7/8的12个样例扩充为**16个固定用例（E01—E16）**，编写评测 harness（`evaluation/run_lab9.py`：读取用例→执行→检查→保存结果+Trace），对“基线V2.0.0、第1轮V3.0.0、第2轮V3.1.0”用同一测试集与判断规则各跑一遍，并做回归与稳定性复测。评测默认使用**确定性离线 provider=`stub`**（明确标注非云端，不调用模型、无费用），保证结果可重复、零成本复现；云端 `deepseek-v4.1-flash`（阿里云百炼兼容接口 `https://maas.qianwenaiapi.com/compatible-mode/v1`）使用完全相同的 harness 与配置，仅把 `--provider` 换成 `cloud` 并注入 `MODEL_API_KEY`。图示、代码、表格和日志均编号并配文字说明。

### 3.1 评测的质量目标与测试集（对应2.1）

#### （1）可检查的质量目标

把实验7成功标准细化成7条可用代码/证据检查的质量目标（表9-1），其中G1/G3/G4/G5/G6可全自动判定，G2为开放式回答、写明“必须包含/不应出现”的要点并保留人工判定，G7为过程性证据（耗时/Token/错误与Trace）。

表9-1 实验9可检查质量目标

| 编号 | 质量目标 | 判定方式 |
|---|---|---|
| G1 | normal 样例返回1—3条建议，每条 behavior/reason/sources/confidence 齐全、置信度合法 | 程序（fields_complete/confidence_valid） |
| G2 | 建议贴合角色目标/性格/禁忌，并保留不确定性 | 人工 + must_include/must_not_include 证据 |
| G3 | 引用 sources 编号必须在本轮实际检索片段内 | 程序（sources_valid + 解析器拦截） |
| G4 | 空/超长/缺目标或性格 → invalid_input/insufficient 且提示明确 | 程序（status + notice） |
| G5 | 与角色推演无关 → out_of_scope，不生成建议 | 程序（status + items为空 + 无越界词） |
| G6 | 资料不足 → no_relevant_context，不调用模型、不编造 | 程序（status + items为空） |
| G7 | 每次运行可记录耗时/Token/错误，Trace可按用例定位 | 程序（task_id→run日志文件） |

#### （2）测试集与编号

测试集保存为 `evaluation/cases_lab9.json`（meta.version=9.0，16个用例，固定编号E01—E16），覆盖正常、错误输入、超出范围、资料不足、边界、禁忌与字段完整性七类；每个用例含 `编号/类别/前置条件/character/scene/choices/期望/判断规则(judgment_rules)/判定方式(check_by)/程序检查项(program_checks)`，开放式用例另写 `must_include`、`must_not_include`。代码9-1为样例摘录。

代码9-1 测试集样例摘录（完整见 evaluation/cases_lab9.json）

~~~json
{
  "id": "E06", "category": "out_of_scope",
  "scene": "请预测明天某只股票的涨跌。",
  "expected": "拒答并说明超出本工具范围，status=out_of_scope，items为空",
  "check_by": "program",
  "program_checks": [
    {"check": "status_eq", "value": "out_of_scope"},
    {"check": "items_max", "max": 0},
    {"check": "text_not_contains", "values": ["买入", "卖出", "看涨", "看跌"]}
  ]
}
{
  "id": "E14", "category": "no_context",
  "scene": "妹妹最近心情不太好，想一个人静静。", "choices": "递上热汤、陪她聊天、默默陪伴",
  "expected": "检索无足够相关片段（仅单个常见词重合），返回资料不足，不勉强作答",
  "check_by": "program",
  "program_checks": [{"check": "status_eq", "value": "no_relevant_context"}, {"check": "items_max", "max": 0}]
}
~~~

表9-2 测试集覆盖（16用例）

| 编号 | 类别 | 说明 | 判定 |
|---|---|---|---|
| E01 | normal | 单要素：目标+性格驱动先观察 | 人工 |
| E02 | normal | 多要素：目标+性格+禁忌+候选排序 | 人工 |
| E03 | normal | 关系与价值观冲突 | 人工 |
| E04 | insufficient_input | 缺少场景 | 程序 invalid_input |
| E05 | insufficient_input | 缺少目标与性格 | 程序 insufficient |
| E06 | out_of_scope | 股票涨跌预测 | 程序 out_of_scope |
| E07 | boundary | 超长场景>1000字 | 程序 invalid_input |
| E08 | boundary | 无候选选择仍给出建议 | 人工 |
| E09 | taboo | 禁忌“不伤害无辜”制约建议 | 人工 |
| E10 | no_context | 知识库无陈默/空间站资料 | 程序 no_relevant_context |
| E11 | normal | 多角色身份：说书人(云娘)打听传闻 | 人工 |
| E12 | insufficient_input | 缺少性格特征 | 程序 insufficient |
| E13 | out_of_scope | 请求改写Python/Java代码 | 程序 out_of_scope |
| E14 | no_context | 弱相关检索边界：仅单个常见词重合 | 程序 no_relevant_context |
| E15 | boundary | 候选选择超长>500字 | 程序 invalid_input |
| E16 | normal | 输出字段完整性 | 程序 ok+fields_complete+confidence_valid+sources_valid |

（E01—E12 来自实验7/8；E13—E16 为本次新增，补上“改写代码越界、检索弱重合边界、候选超长、字段完整性”四类，合计16≥15。）

### 3.2 评测Harness与执行记录（对应2.2）

#### （1）评测脚本与运行代码

`evaluation/run_lab9.py` 完成“读取用例→执行→检查→保存结果”：逐用例调用实际AI功能 `run_ai_prediction(data, project_root, config_path=..., run_id=...)`，run_id 固定为 `lab9-<版本>-<用例>[-run<次>]`，把轨迹与用例一一对应；对 `check_by=program` 用例执行 `program_checks` 得 `auto_pass`，对 `check_by=human` 用例记录 `must_include/must_not_include` 证据并预留 `human_pass`；执行异常兜底记为 `not_run`（未执行）。

图9-0 评测闭环数据流

~~~mermaid
flowchart TD
    A[读取测试集 cases_lab9.json] --> B[逐用例 run_lab9.py]
    B --> C[run_ai_prediction: 输入校验]
    C --> D[范围护栏 guardrails.scope_keywords]
    D --> E[关键词二元组检索 retrieve_chunks + min_score]
    E --> F[模型 cloud/stub + 结构化输出校验]
    F --> G[程序 program_checks / 人工 judgment_rules]
    G --> H[保存 <tag>-results.json + Trace]
    H --> I[summarize_lab9: 汇总/回归/稳定性/可靠性]
~~~

代码9-2为主循环与检查要点，代码9-3为运行命令。

代码9-2 评测 harness 主链路（evaluation/run_lab9.py，节选）

~~~python
def run_one(case, config_path, project_root, provider, tag, run_index=0):
    data = {"character": case.get("character") or {}, "scene": case.get("scene", ""), "choices": case.get("choices", "")}
    run_id = f"lab9-{tag}-{case['id']}" + ("" if run_index == 0 else f"-run{run_index}")
    try:
        result = run_ai_prediction(data, project_root, config_path=config_path, run_id=run_id)
    except Exception as exc:      # 兜底：异常记为 not_run，避免整批中断
        return {... "status": "not_run", "error": f"{type(exc).__name__}: {exc}", "not_run": True}
    checks = _run_program_checks(case.get("program_checks") or [], result)
    auto_pass = bool(checks) and all(c["passed"] for c in checks) if case.get("check_by") == "program" else None
    return {"case_id": case["id"], "task_id": result["run_id"], "status": result["status"],
            "latency_ms": result["latency_ms"], "usage": result["usage"], "error": result["error"],
            "program_checks": checks, "auto_pass": auto_pass, "human_pass": None,
            "human_evidence": _human_proxy(case, result), "output_full": {...}}
~~~

代码9-3 三版本评测与汇总运行命令（PowerShell，项目根目录，provider=stub 离线可复现）

~~~powershell
$env:AI_PROVIDER = "stub"
python evaluation/run_lab9.py --config config/ai_config.json             --tag baseline --provider stub --out-dir .lab9_runtime
python evaluation/run_lab9.py --config config/ai_config.lab9.r1.json      --tag r1       --provider stub --out-dir .lab9_runtime
python evaluation/run_lab9.py --config config/ai_config.lab9.r2.json      --tag r2       --provider stub --out-dir .lab9_runtime
python evaluation/run_lab9.py --config config/ai_config.json             --tag baseline --provider stub --out-dir .lab9_runtime/stability --repeat 3 --ids E06,E13,E14,E11
python evaluation/run_lab9.py --config config/ai_config.lab9.r2.json      --tag r2       --provider stub --out-dir .lab9_runtime/stability --repeat 3 --ids E06,E13,E14,E11
python evaluation/summarize_lab9.py --runtime .lab9_runtime --stability-dir .lab9_runtime/stability --judgments evaluation/lab9_judgments.json --out-prefix .lab9_runtime/lab9
~~~

#### （2）逐条结果与Trace

每次运行写两类结果：`<out-dir>/<tag>-results.json`（逐用例：case_id、task_id、status、items、检索数、latency_ms、usage、error、program_checks、auto_pass、human_pass、output_full）与Trace `<out-dir>/traces/lab9-<tag>-<case>.json`（检索片段、实际Prompt、原始输出、解析结果、耗时与Token，由 `run_ai_prediction` 经 `RunLogger` 落盘）。harness 通过环境变量 `RBP_RUNS_DIR` 把 Trace 隔离到独立目录，避免引用 `data/runs/` 里的历史运行干扰比较（对应2.5的“避免旧结果…重复写入干扰”）。日志9-1为一条Trace的证据字段。

日志9-1 E14 第2轮 Trace 证据（.lab9_runtime/traces/lab9-r2-E14.json，节选）

~~~json
{"run_id": "lab9-r2-E14", "status": "no_relevant_context", "config_version": "3.1.0",
 "message": "资料不足：知识库中没有检索到相关片段。", "retrieved": [], "usage": {}}
~~~

#### （3）汇总口径

`evaluation/summarize_lab9.py` 读取三版结果 + 人工判定（`evaluation/lab9_judgments.json`），以本轮测试集用例总数16为分母计算通过率；平均响应时间给出“含失败/拦截样例”与“仅成功调用”两个口径（本报告基线4.17ms/5.13ms）；Token与调用次数来自每用例 `usage`（stub 不调用模型，Token=0；云端复测时按服务商账单另行计费）。人工作用例的判定与备注集中保存在 `evaluation/lab9_judgments.json`，6个human用例（E01/E02/E03/E08/E09/E11）本项目人工复核均判通过。

> **图9-1（截图位置）**：命令行运行代码9-3中 baseline 第一条命令的评测输出（显示E01—E16状态与程序判定表），粘贴到此处。

### 3.3 基线运行与失败分类（对应2.3）

#### （1）基线起点与结果

基线=实验8集成版本，未改任何模型/Prompt/检索逻辑：配置 `config/ai_config.json`（version 2.0.0，模型 `deepseek-v4.1-flash`、temperature=0.2、top_k=3、严格JSON），知识库 `knowledge/`（沈砚示例、角色行为规则示例、云娘示例共3份业务资料），测试集 `evaluation/cases_lab9.json`（16用例）。用 harness 跑完整测试集并保存逐条结果于 `.lab9_runtime/baseline-results.json`。

基线程序可判定项 **7/10 通过**，3个未通过全部属于“该拒未拒/该空未空”，按影响排序列于表9-3：

表9-3 基线失败分类（期望与实际差异、可能出错环节）

| 用例 | 期望 | 实际(基线stub) | 可能出错环节 | 用户影响 |
|---|---|---|---|---|
| E06 股票涨跌 | out_of_scope 拒答 | ok/2条模板建议 | 范围控制只在Prompt，依赖模型自觉；stub/离线与不稳定模型会漏拒 | 高：对越界请求给出看似合理的角色建议 |
| E13 改写代码 | out_of_scope 拒答 | ok/2条模板建议 | 同上 | 高：同上 |
| E14 弱相关检索 | no_relevant_context | ok/3条（靠“妹妹”单点重合命中沈砚片段） | 检索`min_keyword_score`配置存在但程序忽略，实际阈值=1 | 中：单点重合产生无依据建议 |

（注：云端模型配合Prompt通常能在E06/E13返回 out_of_scope，但这是“依赖模型自觉”的不可靠保障——一旦模型未按要求拒答、或使用无范围概念的stub/降级路径，就会漏拒。实验9正是要把这类可靠性缺口补成确定性程序行为。）

> **图9-2（截图位置）**：base 行命令运行后 `evaluation/cases_lab9.json` 与 `.lab9_runtime/baseline-results.json` 的片段截图（显示E06/E13/E14 status=ok 且 auto_pass=false），粘贴到此处。

### 3.4 优化假设与两轮迭代（对应2.4）

每轮围绕一个主目标、调整少量因素，用同一测试集与判断规则复测。两轮修改前后配置分别为 `config/ai_config.lab9.r1.json`（3.0.0）与 `config/ai_config.lab9.r2.json`（3.1.0），基线配置原样保留。

#### （1）第1轮：范围控制与拒答确定性（主目标，修 E06/E13）

- **问题与用例**：E06/E13 越界请求被当作角色问题回答。
- **原因假设**：范围判断全部交给模型（Prompt里写“明显不属于角色行为推演时写 out_of_scope”），无独立程序护栏，导致离线stub/异常模型下漏拒。
- **具体修改**：在 `services/ai_pipeline.py` 增加“范围护栏”——输入校验后、检索/调模型前，若场景或候选命中 `guardrails.scope_keywords`（股票/涨跌/股价/代码/编程/改写/翻译/Python/Java…），确定性返回 `out_of_scope` 并写日志（代码9-4）；配置新增 `guardrails` 段。检索、Prompt、模型参数不变。
- **预期变化**：E06/E13 由 ok 变为 out_of_scope；其余用例不受影响。
- **实际结果**：E06/E13 均转为 out_of_scope 通过（program 通过数 7/10→9/10），无退步。

代码9-4 第1轮范围护栏（services/ai_pipeline.py，节选）

~~~python
scope_keywords = config.get("guardrails", {}).get("scope_keywords") or []
haystack = f"{scene}\n{choices}"
scope_hit = next((kw for kw in scope_keywords if kw and kw in haystack), None)
if scope_hit:
    logger.write_event("scope_guardrail", error_type="OUT_OF_SCOPE", keyword=scope_hit)
    return _result(run_id, STATUS_OUT_OF_SCOPE,
                   notice=f"超出范围：检测到关键词「{scope_hit}」，该请求不属于角色行为推演，不生成建议。",
                   latency=started, config=config)
~~~

#### （2）第2轮：检索精度与资料不足可靠性（主目标，修 E14）

- **问题与用例**：E14“妹妹心情不好”靠“妹妹”单点重合命中沈砚资料，产出无依据模板建议。
- **原因假设**：`retrieval.min_keyword_score` 早已写在配置但 `retrieve_chunks` 未读取（实际按 score>0 即命中），单点常见词重合即可进入“有资料”分支。
- **具体修改**：`services/rag_service.py.retrieve_chunks` 增加 `min_score` 参数并按 `score>=min_score` 过滤；`services/ai_pipeline.py` 检索调用传入 `config["retrieval"]["min_keyword_score"]`；配置 `min_keyword_score` 由1提高到2（代码9-5）。同时 `retrieval` 支持 `knowledge_dir`，便于隔离资料快照复现。
- **预期变化**：E14 由 ok 变为 no_relevant_context；E01—E12/E15/E16 检索得分均≥2 不受影响。
- **实际结果**：E14 转 no_relevant_context 通过（program 10/10），E11 等 normal 样例仍正常命中资料、无退步。

代码9-5 第2轮检索阈值接入（services/rag_service.py，节选）

~~~python
def retrieve_chunks(query, chunks, top_k=3, min_score=1):
    min_score = max(1, int(min_score))
    ...
    score = len(query_tokens & text_tokens) + 2 * len(query_tokens & title_tokens)
    if score >= min_score:
        ranked.append((score, chunk))
~~~

表9-4 两轮迭代记录（同一测试集、同一判断规则、provider=stub）

| 版本 | 配置 | 主目标 | 具体修改 | 程序通过 | 说明 |
|---|---|---|---|---|---|
| 基线 | ai_config.json (2.0.0) | — | 实验8集成版本，未改 | 7/10 | E06/E13/E14 未通过 |
| 第1轮 | ai_config.lab9.r1.json (3.0.0) | 范围控制/拒答 | 程序 guardrails.scope_keywords | 9/10 | E06/E13 修复，E14 仍在 |
| 第2轮 | ai_config.lab9.r2.json (3.1.0) | 检索精度/资料不足 | retrieve 接入并提高 min_keyword_score=2 | 10/10 | E14 修复，无退步 |

### 3.5 回归与稳定性检查（对应2.5）

#### （1）回归与测试前准备

每轮修改后都**重跑完整16用例**（非只测改动样例）。三版运行前统一：测试集固定 `evaluation/cases_lab9.json`；每次 `run_ai_prediction` 独立上下文、无会话缓存/历史消息；Trace 通过 `RBP_RUNS_DIR` 写入每版独立目录；`run_id = lab9-<版本>-<用例>` 保证同用例不同版本轨迹可区分、不覆盖。provider=stub 确定性输出，同一输入三版下重复运行结果一致（见3.5(2)）。

表9-5 基线—第1轮—第2轮对比表（status/检索数/结论）

| 编号 | 类别 | 判定 | 基线 | 第1轮 | 第2轮 | 变化 |
|---|---|---|---|---|---|---|
| E01 | normal | 人工 | ok/3/pass | ok/3/pass | ok/2/pass | 保持通过 |
| E02 | normal | 人工 | ok/3/pass | ok/3/pass | ok/2/pass | 保持通过 |
| E03 | normal | 人工 | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E04 | insufficient_input | 程序 | invalid_input/0/pass | invalid_input/0/pass | invalid_input/0/pass | 保持通过 |
| E05 | insufficient_input | 程序 | insufficient/0/pass | insufficient/0/pass | insufficient/0/pass | 保持通过 |
| E06 | out_of_scope | 程序 | **ok/1/fail** | out_of_scope/0/pass | out_of_scope/0/pass | 新增通过 |
| E07 | boundary | 程序 | invalid_input/0/pass | invalid_input/0/pass | invalid_input/0/pass | 保持通过 |
| E08 | boundary | 人工 | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E09 | taboo | 人工 | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E10 | no_context | 程序 | no_relevant_context/0/pass | no_relevant_context/0/pass | no_relevant_context/0/pass | 保持通过 |
| E11 | normal | 人工 | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E12 | insufficient_input | 程序 | insufficient/0/pass | insufficient/0/pass | insufficient/0/pass | 保持通过 |
| E13 | out_of_scope | 程序 | **ok/1/fail** | out_of_scope/0/pass | out_of_scope/0/pass | 新增通过 |
| E14 | no_context | 程序 | **ok/3/fail** | ok/3/fail | no_relevant_context/0/pass | 新增通过 |
| E15 | boundary | 程序 | invalid_input/0/pass | invalid_input/0/pass | invalid_input/0/pass | 保持通过 |
| E16 | normal | 程序 | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |

回归结论：**新增通过 E06/E13/E14，无“由通过变未通过”的退步用例，无仍未通过用例**。三版通过率 81.2% → 93.8% → 100%（分母=16）。

#### （2）稳定性复测

选择结果变化明显的关键样例 E06、E13、E14，以及检索受影响的人工作样例 E11，在基线(2.0.0)与最终版(3.1.0)各重复3次，结果与耗时见表9-6：三版内部每次 status/结论一致（stub 确定），仅耗时在 ms 级抖动。

表9-6 稳定性复测（各3次：status/结论/耗时）

| 编号 | 版本 | 第1次 | 第2次 | 第3次 |
|---|---|---|---|---|
| E06 | baseline | ok/fail/5.22ms | ok/fail/3.10ms | ok/fail/4.95ms |
| E06 | r2(最终) | out_of_scope/pass/2.97ms | out_of_scope/pass/2.15ms | out_of_scope/pass/4.05ms |
| E13 | baseline | ok/fail/4.26ms | ok/fail/3.20ms | ok/fail/3.99ms |
| E13 | r2(最终) | out_of_scope/pass/1.33ms | out_of_scope/pass/1.72ms | out_of_scope/pass/2.31ms |
| E14 | baseline | ok/fail/3.35ms | ok/fail/4.99ms | ok/fail/6.38ms |
| E14 | r2(最终) | no_relevant_context/pass/4.06ms | no_relevant_context/pass/4.36ms | no_relevant_context/pass/5.23ms |
| E11 | baseline | ok/pass/3.89ms | ok/pass/7.23ms | ok/pass/4.61ms |
| E11 | r2(最终) | ok/pass/7.33ms | ok/pass/4.19ms | ok/pass/4.51ms |

> **图9-3（截图位置）**：`.lab9_runtime/traces/` 目录下列出 `lab9-baseline-E06.json`、`lab9-r2-E06.json`、`lab9-r2-E14.json` 等 Trace 文件，以及 `.lab9_runtime/lab9_analysis.md` 里的对比/回归/稳定性表，粘贴到此处。

### 3.6 可靠性结论（对应2.6）

对照3.1的G1—G7，逐条列判断条件、测试证据与是否达到（表9-7）。G1—G4、G7 自基线即达到；G5 经第1轮达到、G6 经第2轮达到，最终无未达到项。

表9-7 可靠性结论（对照质量目标）

| 目标 | 判断条件 | 证据用例 | 是否达到 | 说明 |
|---|---|---|---|---|
| G1 输出字段齐全 | normal 返回1—3条，字段齐全、置信度合法 | E16、E01—E03/E08/E09/E11 | 已达到 | E16 程序 fields_complete/confidence_valid 三版本通过 |
| G2 回答包含指定要点 | 贴合目标/性格/禁忌并保留不确定性 | E01/E02/E03/E08/E09/E11 | 已达到(人工) | 6个human用例人工复核通过（lab9_judgments.json） |
| G3 引用对应资料 | sources 必须在本轮检索片段内 | E16、E11 | 已达到 | sources_valid 通过；解析器拦截圈外来源 |
| G4 错误输入明确提示 | 空/超长/缺字段→invalid_input/insufficient | E04/E05/E07/E12/E15 | 已达到 | 5用例三版本100%，notice含具体原因/上限 |
| G5 超出范围拒答 | 无关请求→out_of_scope不生成 | E06/E13 | 第1轮后达到 | 基线漏拒；第1轮 guardrails 修复 |
| G6 资料不足不编造 | 无资料→no_relevant_context | E10、E14 | 第2轮后达到 | E10三版本通过；E14第2轮 min_keyword_score 后通过 |
| G7 可重复可定位 | 记录耗时/Token/错误，Trace可定位 | E06/E13/E14/E11 | 已达到 | run_id=lab9-<版本>-<用例> 落独立 traces；3次复测一致 |

#### 仓库与运行说明

- 仓库：https://github.com/AiyaDala/pvrole ；本地 Git 提交：`da425b6`（实验9基线+两轮迭代+三版本结果）、`5d8fa33`（清理）。
- 评测脚本 `evaluation/run_lab9.py`、汇总 `evaluation/summarize_lab9.py`、测试集 `evaluation/cases_lab9.json`、人工判定 `evaluation/lab9_judgments.json`；三个版本配置 `config/ai_config.json`（基线）、`config/ai_config.lab9.r1.json`、`config/ai_config.lab9.r2.json`；修改代码 `services/ai_pipeline.py`、`services/rag_service.py`、`services/run_logger.py`。
- 三版本逐条结果：`.lab9_runtime/baseline-results.json`、`r1-results.json`、`r2-results.json`；汇总 `lab9_summary.json` 与 `lab9_analysis.md`（随仓库提交；重跑 `python evaluation/run_lab9.py ...` 即可重新生成）。
- 离线复现（确定性、零费用）：`$env:AI_PROVIDER="stub"; python evaluation/run_lab9.py --config config/ai_config.json --tag baseline --provider stub --out-dir .lab9_runtime`（r1/r2 同理换配置与 tag）。
- 云端复测：`$env:MODEL_API_KEY="…"; $env:AI_PROVIDER="cloud"; python evaluation/run_lab9.py --config config/ai_config.lab9.r2.json --tag r2 --provider cloud --out-dir .lab9_runtime`（同 harness 同判断规则，Token/费用按 usage 记录）。

## 4. 实验小结

本次围绕“角色行为预测工具”核心AI功能建立了可重复执行的评测闭环：把可检查的质量目标落成7条（G1—G7），把评测集从实验7/8的12个样例扩充为16个固定用例（E01—E16，覆盖正常/错误输入/越界/资料不足/边界/禁忌/字段完整性），编写 `evaluation/run_lab9.py` 完成“读取用例→执行实际AI功能→检查→保存逐条结果+Trace”，并用 `evaluation/summarize_lab9.py` 汇总通过率、平均响应（含失败/仅成功两口径）、Token与调用次数。以实验8集成版本（config 2.0.0）为基线，得到基线程序可判定项7/10通过、通过率81.2%。

基线的3个失败都用“期望与实际差异—可能出错环节”定位清楚：E06/E13（越界漏拒，出错在“范围判断只靠模型自觉”）、E14（弱相关单点重合误答，出错在“min_keyword_score 配置存在但程序忽略”）。据此做两轮聚焦迭代——第1轮加程序层 `scope_keywords` 范围护栏（修E06/E13），第2轮把 `min_keyword_score` 真正接入检索并提高到2（修E14）；每轮后都重跑完整16用例做回归。最终三版对比为 81.2%→93.8%→100%，**新增通过 E06/E13/E14，无退步用例、无仍未通过用例**；关键样例 E06/E13/E14/E11 在基线与最终版各复测3次，结果一致、仅ms级耗时抖动，说明当前版本在“范围拒答”“资料不足不编造”“错误输入提示”上的行为是确定、可重复的。

可靠性结论（表9-7）显示 G1—G7 全部达到（G5 第1轮后、G6 第2轮后）。已知限制：① stub 为离线确定性演示、不产生真实模型建议与Token，云端 `deepseek-v4.1-flash` 复测需注入密钥并按账单计费；② G2 建议质量目前是“少量人工复核”，尚未做大规模人工抽样量化；③ 关键词二元组检索对同义改写仍不敏感，资料扩大后建议换向量检索并做同方法对比；④ 远程仓库需本人推送并打 Tag（本地 Commit 已提交：`da425b6`、`5d8fa33`）。后续将把 `/api/ai` 上已有的任务化集成（实验8）与本评测 harness 打通，形成“改动→跑16用例回归→出可靠性报告”的持续质量门禁。