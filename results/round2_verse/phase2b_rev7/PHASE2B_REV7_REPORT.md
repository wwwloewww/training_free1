# Phase 2B-Rev7 验收简报

最终状态：**failed**。2B-0 passed；2B-1 passed；2B-2 failed；2B-3 not_run_failed_prior_gate。原因：Exact cached task image operation failed: load。主力执行器：**qwen3.7-plus-2026-05-26**。

2B-1平台官方状态保留为 **FAILED**：原始模型探针和归档上传完成后，终态回调因本轮编排变量覆盖发生 AttributeError。已完整CLI回读、逐成员SHA并核验执行源码，依据原始worker_summary恢复本地回执；独立验收通过，未重跑模型、未修改响应、得分或账本，也未覆盖原OSS状态。见 [artifact_status_recovery.json](artifact_status_recovery.json)。

2B-2实际在SWE缓存镜像load阶段止损：SWE调用0、正式判分0题；并发IMO仅完成1题答案，未判分，消耗6,460Token。本轮Stage2新增未知为0。镜像源SHA检查已通过，但失败子进程stderr未保留，底层原因无法确定；未将基础设施失败记为模型得分0，未修复重跑。2B-3与Phase2C均未启动，预测保持null。见 [calibration_failure_diagnostic.json](calibration_failure_diagnostic.json)。

本轮新增 **136 次调用 / 231,674 确认Token**；结转Rev3–Rev6的885次 / 1,974,025确认Token后，累计 **1,021次 / 2,205,699确认Token**。累计确认加保守预留 **2,505,699/20,000,000**。历史未知始终为 **1笔 / 300,000永久预留**，本轮新增未知 **0笔 / 0预留Token**。历史预留未释放、未改判零消耗。子阶段硬上限仍为0 / 4M / 5M / 11M。

五核心文件 codec.py、codec_core.py、native_streaming.py、broker.py、budget.py 与49dcb6f逐字相同。三项批准契约及历史文件冻结，原生工具、LF/Unicode用例、95%门槛和压力要求均未放宽。E1与三家诊断结转资格及实际应用见 [carry_over_decision.json](carry_over_decision.json)；本轮实际应用结转：**True**。教练禁止结转，只能使用Rev7完整新探针。

预算适配位于冻结五文件之外：新前缀的production-ledger.sqlite保留全部历史事件行；使用同一冻结预算器检查本轮活动账本，再将每笔预留持久化到累计账本，完成后才允许供应商调用。所有全局和子阶段准入都计入历史确认、历史未知及本轮在途预留；本轮未知继续阻止同模型新请求。不会修改旧模型ID、伪造占位调用或清空历史。仅由在途预留造成的临时不足进入有界等待，未发起请求便不重试模型。具体行SHA及用量见账本回执和 [token_summary.json](token_summary.json)。

2B-0实际运行 **137项测试**，结果 **True**（原118项及新增19项，计划总137项）；角色PID1/UID、7对g/h真实重叠、双域并发初始化和三类调用前篡改防护以 [unit_tests_2b.json](unit_tests_2b.json) 的实际回执为准。

| 请求模型 | 角色/候选 | 本轮状态 | 标准闭环 | 12轮压力 | 4K/16K/32K | 本轮调用 |
| --- | --- | --- | --- | --- | --- | --- |
| qwen4-max | coach | passed | 20/20 | True | 通过/通过/通过 | 135 |
| qwen3.7-plus-2026-05-26 | E1 | carried_from_Rev6 | 20/20 | True | 通过/通过/通过 | 0 |
| qwen3.8-flash | E2 | skipped_E1_locked | —/— | — | 未测 | 0 |
| deepseek-v4-pro | optional:deepseek-v4-pro | carried_from_Rev6_diagnostic_failed | 0/10 | — | 通过/通过/通过 | 0 |
| glm-5 | optional:glm-5 | carried_from_Rev6_diagnostic_failed | 0/10 | — | 通过/通过/通过 | 0 |
| MiniMax-M2.5 | optional:MiniMax-M2.5 | carried_from_Rev6_diagnostic_failed | 9/10 | — | 通过/通过/通过 | 0 |

教练调度参数为标准对话并发2、全局最小派发间隔2秒、标准套件结束后冷却30秒再启动压力对话；零重试。实际派发与冷却核验见 [provider_probes.json](provider_probes.json)。E1/E2及三家跨家族候选的结转与跳过均明确标注，历史观测不重复计为本轮调用。三家维持fail_closed_pending_human_review。

本轮原生实流审计：请求记录135、完整响应135、缺失响应0；结果为passed。JSON包含当前与历史结转证据的独立标注，不将旧教练429计为本轮故障，也不把任何缺失响应当作成功。保真诊断见 [argument_fidelity_diagnostic.json](argument_fidelity_diagnostic.json)，未修响应、未重判分。

仅2B-1合格后运行SWE10与IMO10双域净空标定，最多两路域流水线并发，按每题独立episode ID记账；两域均须非0、非饱和，IMO合法标签率100%，且零新增基础设施/协议故障。只有2B-2通过后，才运行单轮3训练+3验证、1个h候选及1次g自更新；训练补选只允许冻结的首批3题全对触发。教练相邻派发至少1秒，完整g差异（即使0字节）、静态/ABC与双域0调用并发SWAP按实际产物记录。未运行的分数与预算预测保持not_run/null。

所有任务仅用Nebula CPU12 / 24GiB / GPU0。SWE217继续延后且无预取，TB16仅附录；Stage1C、Phase2C全量进化、封存集模型评测均未启动。已完成的真实成本及预测见对应JSON，不用合成探针冒充进化成本。

历史核验覆盖 **982份基线Git文件、13211条旧OSS元数据**。884早期对象及Rev2–Rev5封存归档全量size/ETag/LastModified比对并回读固定3样本；Rev6三份归档以及本轮全部新归档全量CLI回读并逐成员SHA验证。任何元数据漂移触发全字节回退并fail-closed。重型副本经验证后清理，仅保留源码和轻量回执，LOG.md只追加。

证据：[验收](phase2b_acceptance.json)、[结转](carry_over_decision.json)、[请求预留](request_bound_recommendations.json)、[实流](native_flight_audit.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[完整g改动](smoke_g.diff)、[预算](token_summary.json)、[Phase2C预测](phase2c_budget_projection.json)、[历史](historical_integrity.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json)、[停机](final_process_shutdown.json)。推送main并核验远端SHA后停止，等待人工审阅。
