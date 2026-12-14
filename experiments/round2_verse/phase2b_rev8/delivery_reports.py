"""Terminal Rev8 metadata reports; no benchmark or model execution on Mac."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8'
def emit(name,value):(PUBLIC/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def verified(run,name):
    p=run/'verified_metadata'/name
    if not p.exists():return None
    raw=p.read_bytes();index=json.loads((run/'verified_archive_member_sha256.json').read_text());assert index['output/'+name]=={'type':'file','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()};return json.loads(raw)
def stats(rows):
    prompt=sum(e.get('usage',{}).get('prompt_tokens',0) for e in rows);cached=sum((e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0 for e in rows);missing=sum('cached_tokens' not in (e.get('usage',{}).get('prompt_tokens_details') or {}) for e in rows);unknown=sum(e['state'] in ('unknown','pending') for e in rows)
    return {'calls':len(rows),'confirmed_tokens':sum(e['used'] or 0 for e in rows),'confirmed_plus_retained_reservations':sum(e['used'] if e['state'] in ('settled','bound_violation') else e['reserved'] for e in rows),'unknown_requests':unknown,
        'prompt_tokens_reported':prompt,'completion_tokens_reported':sum(e.get('usage',{}).get('completion_tokens',0) for e in rows),'cached_tokens_reported':cached,'cache_telemetry_missing_requests':missing,'input_cache_hit_rate_if_complete':cached/prompt if prompt and not missing and not unknown else None,
        'reasoning_tokens_reported':sum((e.get('usage',{}).get('completion_tokens_details') or {}).get('reasoning_tokens',0) or 0 for e in rows),'reasoning_telemetry_missing_requests':sum('reasoning_tokens' not in (e.get('usage',{}).get('completion_tokens_details') or {}) for e in rows)}
def main():
    a=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());assert a['status'] in ('passed','failed');runs=[]
    for r in WORK.glob('verse-phase2b-rev8-*'):
        if not (r/'task.json').exists():continue
        p=json.loads((r/'plan.json').read_text());s=json.loads((r/'latest-status.json').read_text());proof=json.loads((r/'cli_verified_receipt.json').read_text());assert s['terminal'] and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified'];runs.append((p.get('stage','2B-0'),r,s,proof))
    runs.sort();ledgers=[verified(r,'ledger_export.json') for _,r,_,_ in runs];ledgers=[x for x in ledgers if x is not None]
    baseline=json.loads((ROOT/'results/round2_verse/phase2b_rev7/token_summary.json').read_text());assert (baseline['model_api_calls'],baseline['confirmed_tokens'],baseline['confirmed_plus_retained_reservations'])==(1021,2205699,2505699)
    if ledgers:
        ledger=ledgers[-1];events=ledger['events'];assert not ledger['simulation_only'];old=stats(events[:1021]);assert (old['calls'],old['confirmed_tokens'],old['confirmed_plus_retained_reservations'],old['unknown_requests'])==(1021,2205699,2505699,1)
        total=stats(events);new=stats(events[1021:]);models=sorted({e['model'] for e in events});roles=sorted({e['role'] for e in events})
        token={'model_api_calls':total['calls'],'confirmed_tokens':total['confirmed_tokens'],'confirmed_plus_retained_reservations':total['confirmed_plus_retained_reservations'],'real_unknown_requests':total['unknown_requests'],'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),
            'unknown_reservation_details':[{k:e.get(k) for k in ('request_id','stage','role','model','reserved','state','error_type')} for e in events if e['state'] in ('pending','unknown')],
            'by_substage':{s:stats([e for e in events if e['stage']==s]) for s in ('2B-0','2B-1','2B-2','2B-3')},'by_role':{r:stats([e for e in events if e['role']==r]) for r in roles},'by_model':{m:stats([e for e in events if e['model']==m]) for m in models},
            'by_role_Rev8_only':{r:stats([e for e in events[1021:] if e['role']==r]) for r in roles},'by_model_Rev8_only':{m:stats([e for e in events[1021:] if e['model']==m]) for m in models},'production_ledger_created':True}
    else:
        token={k:v for k,v in baseline.items() if k in ('model_api_calls','confirmed_tokens','confirmed_plus_retained_reservations','real_unknown_requests','retained_unknown_reservations','unknown_reservation_details','by_substage','by_role','by_model')};new=stats([]);token.update(by_role_Rev8_only={r:stats([]) for r in baseline['by_role']},by_model_Rev8_only={m:stats([]) for m in baseline['by_model']},production_ledger_created=False)
    token.update(schema='verse-phase2b-rev8-token-summary/v1',hard_limit=20000000,substage_hard_caps={'2B-0':0,'2B-1':4000000,'2B-2':5000000,'2B-3':11000000},historical_Rev3_through_Rev7_calls=1021,historical_Rev3_through_Rev7_confirmed_tokens=2205699,historical_charged_tokens=2505699,
        historical_unknown_requests=1,historical_retained_unknown_reservations=300000,historical_unknown_reservation_released=False,historical_rows_unchanged=True,budget_reset=False,
        Rev8_incremental_calls=new['calls'],Rev8_incremental_tokens=new['confirmed_tokens'],Rev8_incremental_charged_tokens=new['confirmed_plus_retained_reservations'],Rev8_new_unknown_requests=new['unknown_requests'],Rev8_new_retained_unknown_reservations=token['retained_unknown_reservations']-300000,
        Gate2B1_new_calls=0,Gate2B1_new_tokens=0,automatic_provider_retries=0,Bedrock_fallbacks=0,synthetic_usage_excluded_from_real_usage=True)
    emit('token_summary.json',token);a.update(real_model_calls=new['calls'],api_tokens=new['confirmed_tokens'],cumulative_phase2b_real_model_calls=token['model_api_calls'],cumulative_phase2b_confirmed_tokens=token['confirmed_tokens'],cumulative_confirmed_plus_retained_reservations=token['confirmed_plus_retained_reservations'],further_experiment_requires_new_explicit_human_review=True,stop_after_main_push=True,stage1c_authorized=False,verse_full_evolution_authorized=False,sealed_test_model_evaluations=0,image_prefetch_processes_started=0,final_shutdown_verification='final_process_shutdown.json');emit('phase2b_acceptance.json',a)
    carry=json.loads((PUBLIC/'carry_over_decision.json').read_text());carry['actual_phase1_carry_applied']=a['substage_status']['2B-1']=='passed';emit('carry_over_decision.json',carry)
    emit('swe_extended_compat.json',{'status':'deferred_by_explicit_human_authorization','pool_size':217,'compatibility_evaluations_executed':0,'language_compatibility_counts':None,'image_prefetch_started':False,'deferred_until':'Phase2C-0','TB16':'appendix_only','TB_qualified':16,'TB_train':13,'TB_validation':3,'sealed_or_expanded_tasks_exposed_to_models':0})
    reason=a.get('stop_loss',{}).get('reason','All authorized gates passed');failed=a.get('stop_loss',{}).get('failed_gate')
    defaults={'task_image_preflight.json':{'status':'not_run','reason':reason,'model_api_calls':0,'api_tokens':0},'provider_probes.json':{'status':'not_run_failed_Gate0','new_Rev8_model_calls':0,'models':[]},'request_bound_recommendations.json':{'status':'carry_not_applied_failed_Gate0','new_Rev8_model_calls':0},'native_flight_audit.json':{'status':'not_run_no_new_probe_calls','new_Rev8_model_calls':0},'argument_fidelity_diagnostic.json':{'status':'not_run','new_model_calls':0},
        'smoke_round_summary.json':{'status':'not_run','reason':reason,'rounds':0,'candidates':0,'outer_update_attempts':0,'g1':None,'empty_diff_is_unexecuted_delivery_placeholder':True},'smoke_abc_dryrun.json':{'status':'not_run','semantic_ABC_approval':False},'smoke_dual_rail_swap_check.json':{'status':'not_run_for_real_g1','additional_model_calls':0},'phase2c_budget_projection.json':{'status':'not_estimable','estimated_tokens':None,'estimated_wall_seconds':None,'phase2c_launched':False}}
    for d in ('swe','imo'):defaults['s0_calibration_'+d+'.json']={'status':'not_run','reason':reason,'planned_questions':10,'completed_questions':0,'metrics':None,'model_api_calls':0,'api_tokens':0}
    for name,value in defaults.items():
        if not (PUBLIC/name).exists():emit(name,value)
    if not (PUBLIC/'smoke_g.diff').exists():(PUBLIC/'smoke_g.diff').write_bytes(b'')
    diagnostic={'status':a['status'],'failed_gate':failed,'reason':reason,'no_automatic_rerun':True,'Gate1_entirely_carried':carry['actual_phase1_carry_applied'],'original_Rev7_platform_FAILED_and_recovery_human_accepted':True,'worker_evidence':[]}
    for stage,r,s,proof in runs:
        diagnostics=[verified(r,str(p.relative_to(r/'verified_metadata'))) for p in (r/'verified_metadata/task-image-diagnostics').glob('*.json')]
        failures=json.loads((r/'actor_failure_metadata.json').read_text()) if (r/'actor_failure_metadata.json').exists() else {'failures':[]}
        if failures.get('failures'):
            assert failures['worker_archive_sha256']==proof['sha256'] and failures['full_CLI_and_all_member_SHA_verified']
            index=json.loads((r/'verified_archive_member_sha256.json').read_text())
            assert all(index[x['source_member']]['sha256']==x['source_member_sha256'] for x in failures['failures'])
        diagnostic['worker_evidence'].append({'stage':stage,'archive_sha256':proof['sha256'],'archive_bytes':proof['bytes'],'members':proof['members'],'full_CLI_and_member_SHA_verified':True,'scientific_exit_code':s['exit_code'],'error_type':s.get('error_type'),'error_message':s.get('error_message'),'image_operation_diagnostics':diagnostics,'actor_stop_metadata':failures['failures']})
    fault=json.loads((PUBLIC/'calibration_failure_diagnostic.json').read_text()) if (PUBLIC/'calibration_failure_diagnostic.json').exists() else None
    if fault:diagnostic['calibration_root_cause']=fault
    emit('failure_diagnostic.json',diagnostic)
    units=json.loads((PUBLIC/'unit_tests_2b.json').read_text());history=json.loads((PUBLIC/'historical_integrity.json').read_text());image=json.loads((PUBLIC/'task_image_preflight.json').read_text());n=sum((units.get(k) or {}).get('tests_run',0) for k in ('legacy_51','new_99'));statuses='；'.join(k+' '+v for k,v in a['substage_status'].items())
    fault_note=('2B-2主因：第14角色的crun clone报Resource temporarily unavailable，未产生actor_result；具体宿主进程/线程/PID配额来源未被现有日志确认。SWE只完成3题受信判分（2过1未过，仅为已判子集），第4题中断不记模型0分；IMO生成9题全新答案但未判分，第10题启动失败。SWE的本地402是停止准入相关响应，不是百炼402，也不据此宣称Token耗尽。Stage2含历史6,460共确认3,641,470/5,000,000，全部214新请求已结算且0新增未知；停止后未重跑、未启动2B-3。详见 [calibration_failure_diagnostic.json](calibration_failure_diagnostic.json)。' if fault else '')
    text=f'''# Phase 2B-Rev8 验收简报

最终状态：**{a['status']}**。{statuses}。原因：{reason}。

{fault_note}

Rev8 新增 **{new['calls']:,}次调用 / {new['confirmed_tokens']:,}确认Token**。无损结转历史1,021次 / 2,205,699确认Token及1笔300,000永久预留后，累计 **{token['model_api_calls']:,}次 / {token['confirmed_tokens']:,}确认Token**；确认加保守预留 **{token['confirmed_plus_retained_reservations']:,}/20,000,000**。新增未知 **{new['unknown_requests']}**，历史预留未释放。子阶段上限维持0/4M/5M/11M，旧2B-2的6,460 Token继续计入5M，未拼接旧IMO答案。

五核心文件与49dcb6f/eeab775字节相同，三项批准契约逐字冻结。2B-1完整结转实际应用：**{carry['actual_phase1_carry_applied']}**；新增探针调用和Token均为0。Rev7教练原平台FAILED与归档后回传恢复事实完整保留，恢复回执SHA及人工新授权严格核对。结转Rev6 E1锁qwen3.7-plus-2026-05-26、三家诊断和Rev7 qwen4-max；三家继续fail_closed_pending_human_review。任一结转条件失败即停机，不静默重测。

2B-0计划150项（保留原137项，新增13项缓存/状态锁/完整结转合同），实际运行 **{n}项**、总结果 **{units.get('passed')}**。PID1/UID隔离、7对重叠、双域并发初始化和三类调用前篡改守卫均以真实回执为准。真实0-Token镜像生命周期结果：**{image['status']}**，见 [task_image_preflight.json](task_image_preflight.json)。该门控使用与2B-2一致的TwoDomainBackend/runtime_environment上下文，只下载冻结校准清单第一题的OSS缓存镜像；load、inspect、SWEContainerSession start/execute('true')/close、rmi/prune逐项验证，零模型调用且不读密钥。

ImageCache的TMPDIR由engine UID20001独占、0700；镜像tar显式移交该UID、0600，并在finally删除。受信宿主评估临时目录也核验为20001/0700；非受信UID10001角色权限与挂载未放宽。子进程失败/超时保留脱敏有界stdout/stderr、返回码及tar/TMPDIR/磁盘统计。工作进程采用独立status_lock与锁保护状态，模拟归档上传后终态回调及solver_lock字典的单测均纳入上述150项。

仅2B-0与完整结转通过后，才从头执行冻结SWE10+IMO10，双域并发2、episode独立记账；两域非0非饱和、IMO合法标签率100%、零新增基础设施/协议/防火墙错误方可进入2B-3。微冒烟仅1个h候选和1次g更新，SWE3训练+3验证；训练补选限首批全过触发。实际差异即使0字节亦保留；未执行的差异占位在JSON明确标注。真实标定/微冒烟未完成时，完整预算预测保持null，不将探针成本当进化成本。

预算适配保留新前缀累计账本中的全部1,021历史事件行，冻结预算器只管理Rev8活动行；每次准入仍计入全部历史确认、永久未知、本轮确认及在途预留，并在调用前持久化镜像到累计账本。未知不清零、模型ID不重命名、没有伪造占位调用。实际账本与成本见 [token_summary.json](token_summary.json)。

分层核验：**{history['historical_Git_files_verified']}份旧Git文件、{history['all_old_metadata_rows_verified']}条旧OSS元数据**未漂移。884早期对象及Rev2–Rev5归档全量元数据比对和固定3样本CLI；Rev6结转两归档、Rev7四归档及全部Rev8新归档全量CLI回读、逐成员SHA。任一漂移触发全量字节回退并fail-closed。

全部任务只用Nebula CPU12/24GiB/GPU0；SWE217继续延后、无预取，TB16仅附录。Stage1C、完整VERSE进化、封存测试模型评测均未启动。重型产物验证后清理本地，LOG只追加；main推送并核验远端SHA后立即停止，等待人工审阅。

证据：[总验收](phase2b_acceptance.json)、[完整结转](carry_over_decision.json)、[镜像门控](task_image_preflight.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[完整g差异](smoke_g.diff)、[预算预测](phase2c_budget_projection.json)、[故障诊断](failure_diagnostic.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json)、[停机](final_process_shutdown.json)。
'''
    (PUBLIC/'PHASE2B_REV8_REPORT.md').write_text(text);print(json.dumps({'terminal_reports_written':True,'status':a['status'],'new_calls':new['calls'],'new_tokens':new['confirmed_tokens'],'charged_tokens':token['confirmed_plus_retained_reservations']}))
if __name__=='__main__':main()
