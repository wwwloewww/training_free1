"""Metadata arithmetic for human review; changes no limit and sends no model call."""
from pathlib import Path
import json
import math

ROOT=Path(__file__).resolve().parents[3];PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def main():
    prior=json.loads((ROOT/'results/round2_verse/phase2b_rev8/token_summary.json').read_text())
    assert prior['model_api_calls']==1235 and prior['confirmed_plus_retained_reservations']==6140709
    stage2=3641470;global_used=6140709;stage1=global_used-stage2
    evidence=json.loads((ROOT/'work/round2_verse/phase2b_rev8_resume/budget_cost_evidence.json').read_text())
    assert evidence['full_OSS_CLI_readback_verified']
    completed_swe=[r['confirmed_tokens'] for r in evidence['rows']['swe'] if r['completed'] and r['grader_offline']]
    incomplete_swe=sum(r['confirmed_tokens'] for r in evidence['rows']['swe'] if not r['completed'])
    answered=[r for r in evidence['rows']['imo'] if r['completed']]
    imo_tokens=sum(r['confirmed_tokens'] for r in answered);imo_answers=len(answered)
    assert completed_swe==[59001,1402578,963706] and incomplete_swe==1068568 and (imo_tokens,imo_answers)==(141157,9)
    point=math.ceil(sum(completed_swe)/len(completed_swe)*10+imo_tokens/imo_answers*10)
    newcap=13000000
    proposal={'status':'proposed_not_authorized_or_applied','schema':'verse-phase2b-rev8-resume-budget-proposal/v1',
      'requires_explicit_human_approval_before_any_new_model_request':True,'model_requests_after_budget_review_instruction':0,
      'current_caps':{'global':20000000,'2B-0':0,'2B-1':4000000,'2B-2':5000000,'2B-3':11000000},
      'proposed_caps':{'global':20000000,'2B-0':0,'2B-1':4000000,'2B-2':newcap,'2B-3':11000000},
      'only_requested_limit_change':'2B-2 5,000,000 ->13,000,000; aggregate20M and all other limits unchanged',
      'subcaps_are_not_independent_spending_allowances':'Every request must fit both the shared global20M ledger and its substage limit; nominal subcaps cannot be added as an authorization to spend28M.',
      'historical':{'calls':1235,'confirmed_tokens':5840709,'permanent_unknown_reservations':300000,'charged_tokens':global_used,'stage1_charged_tokens':stage1,'stage2_charged_tokens':stage2,'stage3_charged_tokens':0,'all_rows_preserved':True},
      'remaining_under_current_policy':{'global':20000000-global_used,'stage2':5000000-stage2},
      'remaining_if_approved':{'global':20000000-global_used,'stage2':newcap-stage2},
      'planning_observations':{'officially_graded_SWE_episode_tokens':completed_swe,'SWE_graded_sample_size':3,'SWE_completed_sample_total':sum(completed_swe),'SWE_incomplete_episode_tokens_excluded_from_completed_episode_mean':incomplete_swe,'fresh_IMO_answers':imo_answers,'IMO_answer_tokens':imo_tokens,'IMO_officially_graded':0,'source_archive_SHA256':evidence['source_archive_SHA256'],'numeric_metadata_full_CLI_and_member_SHA_verified':True},
      'fresh_full10plus10_planning':{'new_tokens_point_estimate':point,'basis':'10 *mean of3 officially graded SWE episodes +10 *mean of9 fresh IMO answers; existing scores/answers will not be reused','margin_to_proposed_stage2_remaining':newcap-stage2-point,'margin_fraction_of_point_estimate':(newcap-stage2-point)/point,'not_a_confidence_interval_or_guaranteed_upper_bound':True,'sample_small_and_task_costs_variable':True},
      'micro_budget_implication':{'nominal_stage3_cap_stays':11000000,'available_global_tokens_at_calibration_point_estimate':20000000-global_used-point,'available_global_tokens_if_stage2_reaches_proposed_cap':20000000-stage1-newcap,'actual_stage3_allowance':'min(11M subcap, shared global balance, per-request admissible conservative bound)','complete_micro_not_guaranteed':True,'scope_or_gate_criteria_will_not_be_reduced_to_fit':True},
      'approval_implementation_requirements':['No limit changes before explicit approval.','Keep five frozen files including budget.py byte-exact; new SUBCAPS binding lives in the reviewed policy module.','Policy migration affects only a new verified worker ledger copy; verify all1235 prior rows and300K reservation unchanged before/after.','Preserve original5M-policy gate receipts; validate the approved policy with zero-model fuse tests and new gate/config fingerprints before API access.','Carry full accepted coach/E1 qualifications with0 new provider probe calls.','Run fresh frozen SWE10+IMO10, concurrency2, independent episodes; no old answers/scores spliced.','Every request reserves its conservative upper bound against both global and substage caps before transport; no retries/fallbacks or unknown releases.','Any scientific, infrastructure, protocol, unknown-usage or hard-budget failure stops the stage and forbids Stage3.','Only after complete Stage2 acceptance may the unchanged one-inner/one-outer micro run begin; no Phase2C or Stage1C.'],
      'scientific_configuration_unchanged':['five core SHA','three approved contracts','temperature0','thinking enabled','SDK retries0','fixed10+10 splits','no sealed evaluation','no image prefetch','all existing grading and acceptance thresholds'],
      'approval_request':'Approve only the stated2B-2 cap increase to13M with shared20M global hard fuse; otherwise keep all current limits and send no new model request.'}
    (PUBLIC/'budget_adjustment_proposal.json').write_text(json.dumps(proposal,indent=2,ensure_ascii=False)+'\n')
    text=f'''# 2B-2 预算调整方案（待人工批准，未应用）

建议只将 **2B-2 子上限从5,000,000提高至13,000,000 Token**。全阶段总硬上限仍为 **20,000,000**；2B-0=0、2B-1≤4M、2B-3≤11M 保持原值。各子上限不是独立可花额度，所有请求同时受共享20M总账约束，不能将名义子上限相加后花28M。

| 项目 | 当前 | 批准后 |
|---|---:|---:|
| 2B-2 累计上限（含历史） | 5,000,000 | 13,000,000 |
| 2B-2 已使用 | {stage2:,} | 原样保留 |
| 2B-2 可新增使用 | {5000000-stage2:,} | {newcap-stage2:,} |
| 全阶段累计已计费/预留 | {global_used:,} | 原样保留 |
| 全阶段剩余总额度 | {20000000-global_used:,} | 不变 |

历史1,235次请求、5,840,709确认Token及300,000永久未知预留全部保留。旧Rev8失败和中断结果不改写、不清零；本次若获准，从冻结清单重新完整执行SWE10+IMO10，不复用旧答案/得分。

成本依据：上一轮3道已正式判分的SWE分别消耗59,001、1,402,578、963,706 Token，合计{sum(completed_swe):,}；第4道中断消耗1,068,568，仍计入历史支出，但不混入完整题均值。9道全新IMO答案共141,157，尚未判分。按这些观测粗估，全新10+10新增约 **{point:,} Token**；建议子上限提供的新额度{newcap-stage2:,}，比该粗估多{newcap-stage2-point:,}，约{(newcap-stage2-point)/point:.1%}。

这只是小样本工作量估计，不是置信区间或可靠成本上界。任务间差异较大；原始10+10与全部验收门槛保持不变，额度不足时硬停，不缩题、不降输出/推理要求，也不将基础设施中断计成模型0分。

**对2B-3的影响必须明确**：按上述标定粗估，总账给微冒烟留下约 **{20000000-global_used-point:,} Token**；若2B-2用满13M，则只剩 **{20000000-stage1-newcap:,}**。2B-3名义11M不是额外预留，实际可用额度取其子上限与共享总账余额的较小值。因此方案不能保证微冒烟一定完成；若预算熔断，仍按原规则止损，完整进化不启动。

批准后的实施：只在新路径/新账本副本调整策略绑定，五核心文件（包括budget.py）字节SHA保持不变；对新副本做明确授权的策略迁移，逐行验证历史不变。保留当前5M策略的门控回执，在新预算指纹下先验证零Token熔断测试与门控，再读取模型密钥、执行新10+10。调用前同时预留全局和阶段保守上界；历史未知不释放，SDK重试与fallback均为0。2B-2全项通过后才能进入1个h候选、1次g更新的原规格微冒烟。

当前状态：用户已要求先审预算；本方案未获批、未应用。此后新增模型请求为0；当前只推进零Token环境、隔离、镜像生命周期与进程回收门控。

审阅请求：是否批准上述唯一上限变更，并接受2B-3共享余额可能不足、届时硬停的条件？
'''
    (PUBLIC/'BUDGET_ADJUSTMENT_PROPOSAL.md').write_text(text)
    print(json.dumps({'proposal_only':True,'current_stage2_cap':5000000,'proposed_stage2_cap':newcap,'global_cap_unchanged':20000000,'planning_new10plus10_tokens':point,'new_model_calls':0}))

if __name__=='__main__':main()
