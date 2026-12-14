# Phase 2B-Rev8 续跑验收简报

最终状态：**failed**。2B-0 failed；2B-1 not_run_failed_prior_gate；2B-2 not_run_failed_prior_gate；2B-3 not_run_failed_prior_gate。记录原因：phase2b_rev8_resume-fixture-cycle failed; preserve original private evidence, no rerun。

续跑独立于已封存Rev8及零Token根因诊断，旧阶段文件、失败记录、原始账本不改写。本轮150项单测通过，但合成fixture绑定Unix socket时路径过长，真实镜像/回收集成门控未执行。修正目录后曾提交v2，随后依据任一Gate0失败即硬停的规则撤回并核验KILLED；v2未被认定通过，13M策略未激活，模型调用始终为0。详见 [执行边界纠正](execution_boundary_correction.json)。基线main=2a7260b。新增 **0次调用 / 0确认Token**；结转历史 **1,235次 / 5,840,709确认Token +300,000永久预留** 后，累计 **1,235次 / 5,840,709确认Token**，含保守预留 **6,140,709/20,000,000**。新增未知 **0**，历史预留未释放，历史行未修改。

用户明确批准仅将2B-2子上限从5M提高至13M，总硬上限保持20M，其他子上限不变；受测模型运行配置为 **{'2B-0': 0, '2B-1': 4000000, '2B-2': 5000000, '2B-3': 11000000}**。所有阶段共享同一本总账，名义子上限不能相加作为28M支出许可。批准、成本依据和微冒烟共享余额限制见 [预算方案](BUDGET_ADJUSTMENT_PROPOSAL.md) 与 [批准记录](approved_budget_policy.json)。预算测试中的策略迁移仅作用于经SHA核验的新账本副本；完整运行门控通过前不用于模型执行，不修改旧OSS或旧数据库；五核心（包括budget.py）仍逐字冻结。

2B-0运行时回归实际 **150项**，结果 **True**；真实镜像生命周期状态 **not_run**；私有PID1回收与连续执行门控 **not_run_failed_prior_fixture**、实际exec **0**。保留旧5M配置指纹下的完整运行时回执；批准13M后，额外策略检查 **7项**，以独立CPU归档核验全局20M/阶段13M边界、并发原子性、未知预留和1,235行迁移不变。组合门控状态以 [组合回执](approved_policy_gate_composition.json) 为准；运行时门控失败时不激活13M策略，不把独立预算测试冒称为全阶段通过。

私有引擎PID1采用阻塞SIGCHLD+waitpid排空+sigwait，防止退出监控进程积累；原角色nproc=256、PID1/UID10001、独立命名空间、挂载和网络限制保持不变。镜像TMPDIR/tar属主与权限、finally清理和有界脱敏诊断延续Rev8修复；角色失败退出码会在结果文件缺失时保存。

2B-1完整结转实际应用 **False**，新增探针调用与Token均为0。Rev6 E1锁及三家可选诊断、Rev7教练完整探针、原平台FAILED和已审恢复SHA保持原样。可选模型仍fail_closed_pending_human_review；SDK重试/fallback为0，temperature=0、thinking=true，五核心及三项批准契约逐字一致。

2B-2使用冻结SWE10+IMO10重新执行，双域并发2、独立episode记账，不拼接旧答案或得分。SWE报告状态 **not_run**、正式判分 **0/10**；IMO报告状态 **not_run**、正式判分 **0/10**。不足10题的子集不作为全量分数，基础设施中断不记模型0分；分数/合法标签率与故障细目以各标定JSON为准。

微冒烟状态 **not_run**。只有2B-2完整验收通过才允许1个h候选+1次g更新，SWE3训练+3验证、仅首批训练全过触发预注册补选。g差异即使0字节仍保留；未运行占位会在JSON明确标注。双域真并发swap、静态与实质审计按实际回执报告，不把执行完成宣称为正收益。完整成本观测缺失时，Phase2C预算预测保持null；未启动Phase2C、Stage1C或封存测试模型评测。

历史完整性：**1230份既有文件、13226条既有OSS元数据**未漂移。884早期对象/Rev2–Rev5采用已批准的元数据+固定3样本；Rev6结转2归档、Rev7四归档、Rev8三归档、根因诊断两归档及全部本轮归档均全量CLI回读与逐成员SHA。任一漂移须全量字节回退并fail-closed。

全部任务只使用Nebula CPU12/申请24GiB/GPU0。SWE217延后、无预取，TB16仅附录。重型产物留OSS，CLI整包与逐成员SHA验证后删除本地中间副本；LOG仅追加。推送main核对远端SHA后停止，等待人工审阅。

证据：[总验收](phase2b_acceptance.json)、[完整结转](carry_over_decision.json)、[运行时回归](unit_tests_2b.json)、[新策略检查](approved_budget_preflight.json)、[回收门控](engine_reaping_preflight.json)、[镜像门控](task_image_preflight.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[g差异](smoke_g.diff)、[预算预测](phase2c_budget_projection.json)、[故障](failure_diagnostic.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json)、[停机](final_process_shutdown.json)。
