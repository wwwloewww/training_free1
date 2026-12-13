"""Publish the failed Gate1 as-is; no benchmark, model, container or retry."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev3';PUBLIC=ROOT/'results/round2_verse/phase2b_rev3'


def main():
    stop=json.loads((WORK/'STOP_LOSS.json').read_text());assert stop['failed_gate']=='2B-1'
    run=WORK/'verse-phase2b-rev3-probes-20261213-v1';meta=run/'verified_metadata'
    idx=json.loads((run/'verified_archive_member_sha256.json').read_text())
    def read(name):
        raw=(meta/name).read_bytes();assert idx['output/'+name]=={'type':'file','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
        return json.loads(raw)
    detail=read('model-0/result/probe_result.json');summary=read('model-0/result/probe_summary.json');ledger=read('ledger_export.json')
    bad=[e for e in detail['events'] if not e['passed']];assert len(bad)==1 and bad[0]['tag']=='dialog-2-4'
    found=[]
    for path in (meta/'provider-responses').glob('*.json'):
        r=read('provider-responses/'+path.name)
        if 'recovered-2' not in r['request']['messages'][-1]['content']:continue
        content=json.loads(r['response']['choices'][0]['message']['content'])
        assert set(content)=={'verse_content_blocks'}
        found.append({'archive_member':'output/provider-responses/'+path.name,'sha256':idx['output/provider-responses/'+path.name]['sha256'],
             'request_id':r['response']['id'],'provider_model':r['response']['model'],'finish_reason':'stop',
             'response_top_level_keys':list(content),'required_top_level_keys':['text','tool_calls'],
             'usage':r['response']['usage'],'automatic_retries':r['automatic_retries'],'fallbacks':r['fallbacks']})
    assert len(found)==1
    def emit(n,v):(PUBLIC/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
    diagnostic={'schema':'verse-phase2b-rev3-probe-failure/v1','failed_gate':'2B-1','model':'qwen4-max',
        'root_cause':'One valid-usage response mirrored the serialized history envelope (verse_content_blocks) instead of the required plain JSON tool envelope (text, tool_calls); codec rejected it without retry.',
        'actual_failed_request':bad[0],'verified_response_evidence':found[0],
        'dialogs_planned':5,'dialogs_completed':2,'dialogs_with_actual_decode_failure':1,
        'dialogs_censored_by_shared_stop':2,'observed_closed_loop_rate':0.4,'required_closed_loop_rate':0.95,
        'observed_rate_is_not_an_uncensored_model_capability_estimate':True,
        'dialog_requests':25,'valid_decoded_turns_before_stop':24,'decode_failures':1,
        'boundary_requests':3,'all_Qwen4_boundary_stairs_passed':True,'Qwen3_and_all_candidates_not_probed_due_to_stop':True,
        'unknown_usage_requests':0,'in_flight_requests_fully_drained_and_settled':True,'post_failure_prompt_or_codec_changes':False,
        'automatic_retry_or_new_experiment':False,'benchmark_task_content_used':False}
    emit('probe_failure_diagnostic.json',diagnostic)
    p=json.loads((PUBLIC/'provider_probes.json').read_text());p['failure_diagnostic']='probe_failure_diagnostic.json'
    p['models'][0].update(dialogs_with_actual_decode_failure=1,dialogs_censored_by_shared_stop=2,observed_rate_is_censored=True,
                         decode_valid_turns=24,dialog_requests=25,all_three_output_stairs_passed=True)
    p['criteria_interpretation']={'qwen_safe_output_bounds':'Qwen4 passed all three stairs; the mandatory second model was not reached, so the combined criterion is unfulfilled.',
        'qwen_json_closure_at_least_95pct':'Observed2/5; one actual format failure stopped two other dialogs. No rerun.'}
    emit('provider_probes.json',p)
    deferred={'status':'deferred_by_explicit_human_authorization','pool_size':217,'compatibility_evaluations_executed':0,
              'language_compatibility_counts':None,'image_prefetch_started':False,'deferred_until':'Phase2C-0',
              'TB16':'appendix_only','TB_qualified':16,'TB_train':13,'TB_validation':3,'sealed_or_expanded_tasks_exposed_to_models':0}
    emit('swe_extended_compat.json',deferred)
    for domain in ('swe','imo'):
        emit('s0_calibration_'+domain+'.json',{'status':'not_run','reason':'Gate2B-1 failed; 2B-2 prohibited',
             'planned_questions':10,'completed_questions':0,'model_api_calls':0,'api_tokens':0,
             'metrics':None,'selection_frozen_without_model_scores':True,'sealed_tasks_accessed':False})
    emit('smoke_round_summary.json',{'status':'not_run','reason':'Gate2B-1 failed; 2B-3 prohibited','rounds':0,'candidates':0,
         'outer_update_attempts':0,'g1':None,'empty_diff_is_unexecuted_delivery_placeholder':True,
         'synthetic_gate0_fixture_is_not_real_model_smoke':True})
    (PUBLIC/'smoke_g.diff').write_bytes(b'')
    emit('smoke_abc_dryrun.json',{'status':'not_run','reason':'No real g1 produced; Gate2B-3 never entered','semantic_ABC_approval':False})
    emit('smoke_dual_rail_swap_check.json',{'status':'not_run_for_real_g1','reason':'Gate2B-3 never entered',
         'gate0_synthetic_dual_domain_concurrent_swap_passed':True,'gate0_evidence':'PID_isolation.json',
         'real_g1_swap_attempts':0,'additional_model_calls':0})
    emit('phase2c_budget_projection.json',{'status':'not_estimable','reason':'No real Stage2 calibration or Stage3 round; synthetic probe cost cannot estimate benchmark evolution.',
        'estimated_tokens':None,'estimated_wall_seconds':None,'real_benchmark_observations':0,'phase2c_launched':False,
        'measured_probe_cost_only':ledger['confirmed_tokens']})
    a=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());a.update(
         stop_loss_honored=True,failed_gate='2B-1',root_cause='plain JSON tool envelope mismatch',
         overall_acceptance_passed=False,no_automatic_rerun=True,phase2c_authorized=False,stage1c_authorized=False,
         sealed_test_model_evaluations=0,image_prefetch_processes_started=0,invalid_preexecution_withdrawals=0,
         real_production_stage2_or_stage3_calls=0,
         stop_after_main_push=True,final_shutdown_verification='final_process_shutdown.json')
    emit('phase2b_acceptance.json',a)
    (PUBLIC/'PHASE2B_REV3_REPORT.md').write_text('''# Phase 2B-Rev3 验收简报：2B-1 失败止损

本轮通过 Gate 2B-0，随后在 Gate 2B-1 真实失败并止损。共 **28 次真实请求、117,017 Token / 20,000,000**，全部用量已结算，未知请求及保留预留均为 **0**。未启动 2B-2、2B-3、Phase 2C、Stage 1C 或任何封存集模型评测。

| 验收项 | 实际结果 |
| --- | --- |
| 原 Phase2A 回归 / 基础契约 / IMO 契约 / 新 PID 契约 | 51/51、12/12、9/9、5/5，共 77/77 通过 |
| 真实双轨离线合成循环 | 通过；17 个角色容器全部为私有 PID1，7 对实际交叠 g/h 检查通过 |
| 双域并发初始化 | SWE 与 IMO 均通过双向同步屏障证明 g/h 同时存活且命名空间不同；S0 字节与模式一致、g 不进入 h、零新增模型调用 |
| 正式 UID 负向隔离 | executor / optimizer / outer_meta 均覆盖，私有 IMO CSV 路径不挂载、不可见、不可读；CSV 0400、宿主映射 UID110000 |
| 调用前防篡改 | S0 字节、S0 模式、g 字节三项均在能力分配和调用前拒绝 |
| qwen4-max 长输出 | 4096 / 16384 / 32768 三档通过，未截断；扣除明确报告的推理量后正文为 1,537 / 9,601 / 32,001 Token |
| qwen4-max 多轮闭环 | 2/5 完成，观察闭环率 40%，低于 95%；1 条真实格式错误，另 2 条被共享止损信号截停 |
| 其余四个模型 | qwen3.6-plus-2026-04-02、DeepSeek、GLM、MiniMax 均未探测；不能据此判定其可用性或能力 |
| 双域标定 / 单轮微冒烟 / 真实 g1 | 均未执行；smoke_g.diff 为明确标注的 0 字节未执行占位，Phase2C 成本不可估算 |
| 扩展 SWE217 / TB16 | SWE217 按人工裁定延后且无预取；语言兼容计数未测量。TB16 继续仅为附录 |

失败响应具有正常 finish_reason=stop、完整实际用量与正确模型身份，但将入站历史的 `verse_content_blocks` 包装反射为出站格式，未遵守要求的 `text` + `tool_calls` 顶层工具信封。编解码器按原规则拒收，没有修提示、改解码器、重试或另起任务刷结果。已接纳的在途调用全部排空并结算。24/25 个已发起对话请求正确解码；该单步比例不替代整条闭环门槛。40% 是止损下观察值，不能作为五条完整、未截停对话的模型能力估计。合成内容与完整脱敏失败上下文只保存在私有 OSS。

本轮只提交两份有效 CPU 包（12CPU / 24GiB / GPU0）：一份离线架构验收、一份真实百炼探针。提交前完成静态命名、路径、配置及资源核对，无无效撤回包。离线合成 g 更新与并发交换仅证明工程链路，不是 2B-3 模型自修改结果。

历史校验采用明确批准的分层策略：884 个旧对象（261,080,006,073 字节）的先前全量 CLI 读回证明逐项锚定；本轮对全部旧对象元数据（含 size、ETag、LastModified）100% 比较，13,191 条旧元数据与 616 个基线 Git 文件无损；固定抽样 3 对象全量 CLI 校验，Rev2 三份止损归档全量 CLI 及逐成员校验。**本轮没有重复读回全部 261GB**。任何旧元数据漂移均要求全字节回退并 fail-closed，即使内容 SHA 相同也中止。

批准的 generic_coach、fixed_g_hygiene_audit 与 control_start_spec_v2 三项逐字复用。9c03b418 与 Rev2 全部源文件、结果和 OSS 对象永久只读；根 LOG.md 仅末尾追加。本轮新 worker 与交付归档全部经过独立 OSS CLI 全字节及逐成员 SHA 校验后清理本机日志、合成长输出和账本副本。密钥只在进程内存中，临时加密交接对象领取后已删除；无权重下载或镜像预取。

详见 [验收](phase2b_acceptance.json)、[单测](unit_tests_2b.json)、[PID](PID_isolation.json)、[UID](UID_negative_isolation.json)、[探针](provider_probes.json)、[格式错误诊断](probe_failure_diagnostic.json)、[预算](token_summary.json)、[历史](historical_integrity.json)、[OSS归档](delivery_archive.json)、[清理](local_storage_cleanup.json) 与 [进程终态](final_process_shutdown.json)。main 推送及远端 SHA 核对完成后立即停止，等待新的人工审阅；本轮失败不授予继续实验或修复重跑权限。
''')
    print(json.dumps({'stop_loss_reports_written':True,'root_cause':'output envelope reflected input-history format','closure_completed':2,'planned_dialogs':5,'censored_by_stop':2,'tokens':ledger['confirmed_tokens']}))


if __name__=='__main__':main()
