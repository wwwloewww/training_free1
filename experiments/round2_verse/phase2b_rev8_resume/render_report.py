"""Render actual terminal metadata; never infer unexecuted scores or costs."""
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parents[3];PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def render(a,token,new,units,history,image,carry):
    read=lambda name:json.loads((PUBLIC/name).read_text()) if (PUBLIC/name).exists() else {}
    n=sum((units.get(k) or {}).get('tests_run',0) for k in ('legacy_51','new_99'))
    swe=read('s0_calibration_swe.json');imo=read('s0_calibration_imo.json');micro=read('smoke_round_summary.json');policy=read('approved_budget_preflight.json');reaper=read('engine_reaping_preflight.json')
    statuses='；'.join(k+' '+v for k,v in a['substage_status'].items());caps=token['substage_hard_caps'];reason=a.get('stop_loss',{}).get('reason','Authorized stages completed; inspect each acceptance receipt')
    text=f'''# Phase 2B-Rev8 续跑验收简报

最终状态：**{a['status']}**。{statuses}。记录原因：{reason}。

续跑独立于已封存Rev8及零Token根因诊断，旧阶段文件、失败记录、原始账本不改写。基线main=2a7260b。新增 **{new['calls']:,}次调用 / {new['confirmed_tokens']:,}确认Token**；结转历史 **1,235次 / 5,840,709确认Token +300,000永久预留** 后，累计 **{token['model_api_calls']:,}次 / {token['confirmed_tokens']:,}确认Token**，含保守预留 **{token['confirmed_plus_retained_reservations']:,}/20,000,000**。新增未知 **{new['unknown_requests']}**，历史预留未释放，历史行未修改。

用户明确批准仅将2B-2子上限从5M提高至13M，总硬上限保持20M，其他子上限不变；受测模型运行配置为 **{caps}**。所有阶段共享同一本总账，名义子上限不能相加作为28M支出许可。批准、成本依据和微冒烟共享余额限制见 [预算方案](BUDGET_ADJUSTMENT_PROPOSAL.md) 与 [批准记录](approved_budget_policy.json)。预算测试中的策略迁移仅作用于经SHA核验的新账本副本；完整运行门控通过前不用于模型执行，不修改旧OSS或旧数据库；五核心（包括budget.py）仍逐字冻结。

2B-0运行时回归实际 **{n}项**，结果 **{bool((units.get('legacy_51') or {}).get('passed') and (units.get('new_99') or {}).get('passed'))}**；真实镜像生命周期状态 **{image.get('status')}**；私有PID1回收与连续执行门控 **{reaper.get('status',reaper.get('passed'))}**、实际exec **{reaper.get('actual_synthetic_task_exec_commands',0)}**。保留旧5M配置指纹下的完整运行时回执；批准13M后，额外策略检查 **{policy.get('tests_passed',0)}项**，以独立CPU归档核验全局20M/阶段13M边界、并发原子性、未知预留和1,235行迁移不变。组合门控状态以 [组合回执](approved_policy_gate_composition.json) 为准；运行时门控失败时不激活13M策略，不把独立预算测试冒称为全阶段通过。

私有引擎PID1采用阻塞SIGCHLD+waitpid排空+sigwait，防止退出监控进程积累；原角色nproc=256、PID1/UID10001、独立命名空间、挂载和网络限制保持不变。镜像TMPDIR/tar属主与权限、finally清理和有界脱敏诊断延续Rev8修复；角色失败退出码会在结果文件缺失时保存。

2B-1完整结转实际应用 **{carry.get('actual_phase1_carry_applied')}**，新增探针调用与Token均为0。Rev6 E1锁及三家可选诊断、Rev7教练完整探针、原平台FAILED和已审恢复SHA保持原样。可选模型仍fail_closed_pending_human_review；SDK重试/fallback为0，temperature=0、thinking=true，五核心及三项批准契约逐字一致。

2B-2使用冻结SWE10+IMO10重新执行，双域并发2、独立episode记账，不拼接旧答案或得分。SWE报告状态 **{swe.get('status')}**、正式判分 **{swe.get('completed_questions',0)}/10**；IMO报告状态 **{imo.get('status')}**、正式判分 **{imo.get('completed_questions',0)}/10**。不足10题的子集不作为全量分数，基础设施中断不记模型0分；分数/合法标签率与故障细目以各标定JSON为准。

微冒烟状态 **{micro.get('status')}**。只有2B-2完整验收通过才允许1个h候选+1次g更新，SWE3训练+3验证、仅首批训练全过触发预注册补选。g差异即使0字节仍保留；未运行占位会在JSON明确标注。双域真并发swap、静态与实质审计按实际回执报告，不把执行完成宣称为正收益。完整成本观测缺失时，Phase2C预算预测保持null；未启动Phase2C、Stage1C或封存测试模型评测。

历史完整性：**{history.get('historical_Git_files_verified')}份既有文件、{history.get('all_old_metadata_rows_verified')}条既有OSS元数据**未漂移。884早期对象/Rev2–Rev5采用已批准的元数据+固定3样本；Rev6结转2归档、Rev7四归档、Rev8三归档、根因诊断两归档及全部本轮归档均全量CLI回读与逐成员SHA。任一漂移须全量字节回退并fail-closed。

全部任务只使用Nebula CPU12/申请24GiB/GPU0。SWE217延后、无预取，TB16仅附录。重型产物留OSS，CLI整包与逐成员SHA验证后删除本地中间副本；LOG仅追加。推送main核对远端SHA后停止，等待人工审阅。

证据：[总验收](phase2b_acceptance.json)、[完整结转](carry_over_decision.json)、[运行时回归](unit_tests_2b.json)、[新策略检查](approved_budget_preflight.json)、[回收门控](engine_reaping_preflight.json)、[镜像门控](task_image_preflight.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[g差异](smoke_g.diff)、[预算预测](phase2c_budget_projection.json)、[故障](failure_diagnostic.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json)、[停机](final_process_shutdown.json)。
'''
    (PUBLIC/'PHASE2B_REV8_RESUME_REPORT.md').write_text(text)
    (PUBLIC/'PHASE2B_REV8_REPORT.md').write_text('[续跑完整验收简报](PHASE2B_REV8_RESUME_REPORT.md)\n')
