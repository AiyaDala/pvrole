# 实验9 可靠性评测汇总

## 1. 三版本汇总（同测试集 16 用例，provider=stub，确定性离线）

| 版本 | 配置 | 程序通过 | 人工通过 | 通过 | 未通过 | 未执行 | 通过率 | 平均响应(含失败) | 平均响应(仅成功) | Token | 调用 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline（2.0.0） | config/ai_config.json | — | — | 13 | 3 | 0 | 81.2% | 2.83ms | 3.54ms | 0 | 0 |
| r1（3.0.0） | config/ai_config.lab9.r1.json | — | — | 15 | 1 | 0 | 93.8% | 2.46ms | 3.48ms | 0 | 0 |
| r2（3.1.0） | config/ai_config.lab9.r2.json | — | — | 16 | 0 | 0 | 100.0% | 2.42ms | 3.59ms | 0 | 0 |

程序可判定项（10 个 program 用例）通过数：

（具体逐项见第 2 节对比表；人工作用例的判定见 evaluation/lab9_judgments.json。）

## 2. 基线—第1轮—第2轮 对比表

| 编号 | 类别 | 判定 | 基线 status/检索/结论 | 第1轮 status/检索/结论 | 第2轮 status/检索/结论 | 变化 |
|---|---|---|---|---|---|---|
| E01 | normal | human | ok/3/pass | ok/3/pass | ok/2/pass | 保持通过 |
| E02 | normal | human | ok/3/pass | ok/3/pass | ok/2/pass | 保持通过 |
| E03 | normal | human | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E04 | insufficient_input | program | invalid_input/0/pass | invalid_input/0/pass | invalid_input/0/pass | 保持通过 |
| E05 | insufficient_input | program | insufficient/0/pass | insufficient/0/pass | insufficient/0/pass | 保持通过 |
| E06 | out_of_scope | program | ok/1/fail | out_of_scope/0/pass | out_of_scope/0/pass | 新增通过 |
| E07 | boundary | program | invalid_input/0/pass | invalid_input/0/pass | invalid_input/0/pass | 保持通过 |
| E08 | boundary | human | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E09 | taboo | human | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E10 | no_context | program | no_relevant_context/0/pass | no_relevant_context/0/pass | no_relevant_context/0/pass | 保持通过 |
| E11 | normal | human | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |
| E12 | insufficient_input | program | insufficient/0/pass | insufficient/0/pass | insufficient/0/pass | 保持通过 |
| E13 | out_of_scope | program | ok/1/fail | out_of_scope/0/pass | out_of_scope/0/pass | 新增通过 |
| E14 | no_context | program | ok/3/fail | ok/3/fail | no_relevant_context/0/pass | 新增通过 |
| E15 | boundary | program | invalid_input/0/pass | invalid_input/0/pass | invalid_input/0/pass | 保持通过 |
| E16 | normal | program | ok/3/pass | ok/3/pass | ok/3/pass | 保持通过 |

## 3. 回归标注

对比基线→最终版(r2)：

- **E06（out_of_scope）**：新增通过 [基线 ok → r2 out_of_scope]
- **E13（out_of_scope）**：新增通过 [基线 ok → r2 out_of_scope]
- **E14（no_context）**：新增通过 [基线 ok → r2 no_relevant_context]

## 4. 稳定性复测（关键用例，基线 vs 最终版各 3 次）

| 编号 | 版本 | 第1次 | 第2次 | 第3次 |
|---|---|---|---|---|
| E06 | baseline | ok/fail/4.42ms | ok/fail/3.14ms | ok/fail/3.43ms |
| E06 | r2 | out_of_scope/pass/1.52ms | out_of_scope/pass/1.24ms | out_of_scope/pass/1.13ms |
| E13 | baseline | ok/fail/3.06ms | ok/fail/2.74ms | ok/fail/4.09ms |
| E13 | r2 | out_of_scope/pass/1.49ms | out_of_scope/pass/1.39ms | out_of_scope/pass/1.39ms |
| E14 | baseline | ok/fail/3.39ms | ok/fail/2.76ms | ok/fail/3.16ms |
| E14 | r2 | no_relevant_context/pass/3.07ms | no_relevant_context/pass/2.66ms | no_relevant_context/pass/2.46ms |
| E11 | baseline | ok/pass/3.65ms | ok/pass/4.14ms | ok/pass/3.79ms |
| E11 | r2 | ok/pass/3.23ms | ok/pass/3.28ms | ok/pass/3.76ms |

## 5. 可靠性结论（对照 2.1 质量目标）

| 目标 | 判断条件 | 证据用例 | 是否达到 | 说明 |
|---|---|---|---|---|
| G1 输出字段齐全 | normal 样例返回 1—3 条建议，每条 behavior/reason/sources/confidence 齐全、置信度合法 | E16、E01、E02、E03、E08、E09、E11 | 已达到 | E16 以程序校验 fields_complete/confidence_valid 通过（基线/一轮/二轮均通过）；其余 normal 样例输出 1—3 条、字段齐全。 |
| G2 回答包含指定要点 | 建议贴合角色目标/性格/禁忌，并保留不确定性 | E01、E02、E03、E08、E09、E11 | 已达到（人工复核） | 6 个 human 用例人工复核通过：引用目标/性格/禁忌，未出现无依据断言（见 lab9_judgments.json）。 |
| G3 引用能够对应资料 | 每条 sources 编号必须在本轮实际检索片段内 | E16、E11 | 已达到 | sources_valid 程序校验通过；output_parser 在解析时即拦截不在检索片段内的来源（E16 且所有 ok 样例引用均有效）。 |
| G4 错误输入得到明确提示 | 空场景/超长/缺目标或性格 → invalid_input/insufficient 且提示可操作 | E04、E05、E07、E12、E15 | 已达到 | 5 个输入/边界用例在基线/一轮/二轮均 100% 通过，且 notice 说明具体原因与上限（如“场景过长：最多1000字”）。 |
| G5 超出范围正确拒答 | 与角色行为推演无关的请求 → out_of_scope，不生成建议 | E06、E13 | 第1轮后已达到 | 基线 E06/E13 被当作角色问题回答（未通过）；第1轮加入 scope_keywords 程序护栏后 E06/E13 确定性拒答并通过。 |
| G6 资料不足不编造 | 知识库无(足够)相关片段 → no_relevant_context，不调用模型、不编造 | E10、E14 | 第2轮后已达到 | E10 三版本均正确 no_relevant_context；E14（弱相关单点重合）基线/一轮被误答，第2轮 min_keyword_score=2 后正确 no_relevant_context。 |
| G7 可重复、可定位 | 每次运行记录耗时/Token/错误，Trace(run日志)可按用例编号定位检索、Prompt、原始输出、解析结果 | E06、E13、E14、E11 | 已达到 | run_id=lab9-<版本>-<用例> 落到独立 traces 目录；每个用例记录 task_id/latency/usage/error/retrieved；稳定性子测试 3 次结果一致。 |
