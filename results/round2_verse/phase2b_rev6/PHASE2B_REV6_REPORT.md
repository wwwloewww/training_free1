# Phase 2B-Rev6 验收简报

本轮最终状态：**failed**。2B-0 passed；2B-1 failed；2B-2 not_run_failed_prior_gate；2B-3 not_run_failed_prior_gate。门禁原因：No fully passed coach and registered E1/E2 lock; bounded cross-family diagnostics completed; stop before 2B-2；未满足项：qwen_json_closure_at_least_95pct, qwen_zero_unknown。锁定执行器：**qwen3.7-plus-2026-05-26**。

执行器 qwen3.7-plus-2026-05-26 已独立达标并锁定，E2因此跳过。教练标准闭环为20/20、三级输出全过，但12轮压力在第7次请求收到上游HTTP 429（角色代理呈现503），未取得该请求用量；保留完整300,000 Token预留，不按零消耗结算、不重试。教练必过标准未满足，故整体止于2B-1，未启动2B-2/3。门禁字段qwen_json_closure_at_least_95pct同时检查主力整体通过状态，其失败不表示两项20/20观测被改判。

本轮新增 **369 次请求、877,694 Token**；结转 Rev3/Rev4/Rev5 的 516 次 / 1,096,331 Token 后，累计 **885 次、1,974,025 确认 Token**。确认加保守预留 **2,274,025 / 20,000,000**，未知请求 **1**。子阶段上限维持0 / 4M / 5M / 11M，可选跨家族各600K。旧账本仅校验后复制到新前缀继续累计，历史事件行与预算设置保留。

原生工具编解码与流式聚合三份文件逐字冻结于3a5e94d，继续使用 VERSE_NATIVE_OPENAI_TOOLS_V1；不解析content作为工具、不二次反转义、不补齐末尾LF、不放宽91字符diff或嵌套Unicode目标。模型准入、预算分类与阶段授权发生必要变更，按SHA门控完整重跑qwen4-max。本轮教练结转/重跑的实际证明见 [SHA裁定](coach_carry_decision.json)。

2B-0实测单测 **118项，整体通过**；计划完整保留104项并新增14项阶梯/SHA编排契约。17角色PID1/UID、7对并发g/h、双域并发初始化与三类S0调用前防篡改以 [实际单测与隔离回执](unit_tests_2b.json) 为准。

执行器按E1（qwen3.7-plus指定日期快照，唯一别名仅作获批后备）→E2（qwen3.8-flash唯一最新快照或别名）顺序，首个20×6标准闭环>=19/20、12轮压力和三级边界全过且零未知/重试/回退/身份漂移的候选锁定。模型目录仅在2B-1开始查询一次。无论阶梯是否成功，均在4M累计子上限和每模型600K边界内完成三家可选有限诊断；不把跨家族模型或qwen4-max私自改为执行器。

| 请求模型 | 阶梯/角色 | 状态 | 标准闭环 | 12轮压力 | 4K/16K/32K |
| --- | --- | --- | --- | --- | --- |
| qwen4-max | coach | failed | 20/20 | False | 通过/通过/通过 |
| qwen3.7-plus-2026-05-26 | E1 | passed | 20/20 | True | 通过/通过/通过 |
| qwen3.8-flash | E2 | skipped_E1_locked | —/— | — | 未测 |
| deepseek-v4-pro | optional:deepseek-v4-pro | failed | 0/10 | None | 通过/通过/通过 |
| glm-5 | optional:glm-5 | failed | 0/10 | None | 通过/通过/通过 |
| MiniMax-M2.5 | optional:MiniMax-M2.5 | failed | 9/10 | None | 通过/通过/通过 |

参数保真与原生实流逐项证据见 [保真诊断](argument_fidelity_diagnostic.json) 和 [实流核验](native_flight_audit.json)。已识别的末尾LF省略：标准16次、独立压力0次；其他错误按原样记录，未修响应、未重判分。请求保持temperature=0、thinking=true、stream/include_usage=true、SDK重试0；GLM-5有工具时配置tool_stream=true，其余省略。服务端有效采样参数若无遥测则不伪造，文档已知归一化行为在参数审计中披露。

本轮369份请求记录覆盖全部新增调用，368份完整响应，缺失响应1份；原生帧/历史错误0项、模型身份漂移0项，历史工具配对842项、精确推理保留749项。供应商失败保留为缺失观测，实流审计整体不伪报全通过。

仅成功锁定并通过最终主力门禁后执行真实双域S0 10+10和单轮3训练+3验证微冒烟。净空要求非0且非饱和，官方离线判分、合法标签、Token/缓存与基础设施状态见对应JSON；未运行指标保持not_run/null，空占位diff不冒充真实g产物。所有工作使用Nebula CPU12 /24GiB/GPU0；SWE217延后且无预取，TB16仅附录。未启动Stage1C、完整进化或任何封存集模型评测。

分层历史核验覆盖 **879个基线Git文件、13206条旧对象元数据**；884早期对象和Rev2–Rev4已验归档保持全量size/ETag/LastModified对比，3个固定样本与Rev5三份归档全量CLI读回并逐成员验SHA。任何漂移都会触发完整字节回退并fail-closed。本轮新归档均存独立Rev6前缀，完整CLI/成员SHA验证后清理本地副本；三契约逐字复用，LOG.md仅追加。

证据：[验收](phase2b_acceptance.json)、[探针](provider_probes.json)、[请求预留](request_bound_recommendations.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[完整g改动](smoke_g.diff)、[预算](token_summary.json)、[Phase2C推算](phase2c_budget_projection.json)、[历史](historical_integrity.json)、[归档](delivery_archive.json)、[本地清理](local_storage_cleanup.json)、[进程终态](final_process_shutdown.json)。推送main并核验远端SHA后立即停止，等待人工审阅。
