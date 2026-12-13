"""Terminal report assembly from verified evidence; never runs experiments."""
from pathlib import Path
import collections
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev7';PUBLIC=ROOT/'results/round2_verse/phase2b_rev7'
MODELS=['qwen4-max','qwen3.7-plus-2026-05-26','qwen3.8-flash','deepseek-v4-pro','glm-5','MiniMax-M2.5']


def emit(n,v):(PUBLIC/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')


def terminal_reports():
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());assert acceptance['status'] in ('passed','failed')
    runs=[]
    for r in WORK.glob('verse-phase2b-rev7-*'):
        if not (r/'task.json').exists():continue
        plan=json.loads((r/'plan.json').read_text());status=json.loads((r/'latest-status.json').read_text());proof=json.loads((r/'cli_verified_receipt.json').read_text())
        assert status['terminal'] and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
        runs.append((plan.get('stage','2B-0'),r,plan,status,proof))
    runs.sort(key=lambda x:x[0]);assert runs
    def read(r,name):
        p=r/'verified_metadata'/name
        if not p.exists():return None
        raw=p.read_bytes();idx=json.loads((r/'verified_archive_member_sha256.json').read_text());assert idx['output/'+name]=={'type':'file','bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
        return json.loads(raw)
    ledgers=[(r,read(r,'ledger_export.json')) for _,r,_,_,_ in runs]
    ledgers=[x for x in ledgers if x[1] is not None]
    ledger=ledgers[-1][1] if ledgers else None
    if ledger:
        events=ledger['events'];assert ledger['simulation_only'] is False
        assert len(events)>=885 and sum(e['used'] or 0 for e in events[:885])==1974025
        def stats(rows):
            prompt=sum(e.get('usage',{}).get('prompt_tokens',0) for e in rows)
            completion=sum(e.get('usage',{}).get('completion_tokens',0) for e in rows)
            cached=sum((e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0 for e in rows)
            missing=sum('cached_tokens' not in (e.get('usage',{}).get('prompt_tokens_details') or {}) for e in rows)
            return {'calls':len(rows),'confirmed_tokens':sum(e['used'] or 0 for e in rows),'prompt_tokens_reported':prompt,'completion_tokens_reported':completion,'input_cache_hit_rate_if_complete':cached/prompt if not missing and prompt else None,
              'confirmed_plus_retained_reservations':sum(e['used'] if e['state'] in ('settled','bound_violation') else e['reserved'] for e in rows),
              'unknown_requests':sum(e['state'] in ('pending','unknown') for e in rows),
              'cached_tokens_reported':sum((e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0 for e in rows),
              'cache_telemetry_missing_requests':sum('cached_tokens' not in (e.get('usage',{}).get('prompt_tokens_details') or {}) for e in rows),
              'reasoning_tokens_reported':sum((e.get('usage',{}).get('completion_tokens_details') or {}).get('reasoning_tokens',0) or 0 for e in rows),
              'reasoning_telemetry_missing_requests':sum('reasoning_tokens' not in (e.get('usage',{}).get('completion_tokens_details') or {}) for e in rows)}
        MODELS[:]=sorted(set(MODELS)|{e['model'] for e in events})
        total=stats(events);new=stats(events[885:])
        token={'schema':'verse-phase2b-rev7-token-summary/v1','hard_limit':20000000,'substage_hard_caps':{'2B-0':0,'2B-1':4000000,'2B-2':5000000,'2B-3':11000000},
               'model_api_calls':total['calls'],'confirmed_tokens':total['confirmed_tokens'],'confirmed_plus_retained_reservations':total['confirmed_plus_retained_reservations'],
               'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),'real_unknown_requests':total['unknown_requests'],
               'unknown_reservation_details':[{'request_id':e['request_id'],'stage':e['stage'],'role':e['role'],'model':e['model'],'retained_bound':e['reserved'],'state':e['state'],'error_type':e.get('error_type')} for e in events if e['state'] in ('pending','unknown')],
               'historical_Rev3_Rev4_Rev5_Rev6_calls':885,'historical_Rev3_Rev4_Rev5_Rev6_tokens':1974025,'Rev7_incremental_calls':new['calls'],'Rev7_incremental_tokens':new['confirmed_tokens'],
               'by_substage':{s:stats([e for e in events if e['stage']==s]) for s in ('2B-0','2B-1','2B-2','2B-3')},
               'by_role':{r:stats([e for e in events if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model':{m:stats([e for e in events if e['model']==m]) for m in MODELS},
               'by_role_Rev7_only':{r:stats([e for e in events[885:] if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model_Rev7_only':{m:stats([e for e in events[885:] if e['model']==m]) for m in MODELS},
               'production_ledger_created':True,'historical_ledgers_unchanged':True,'budget_reset':False,'synthetic_usage_excluded_from_real_usage':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0}
    else:
        prior=json.loads((ROOT/'results/round2_verse/phase2b_rev6/token_summary.json').read_text())
        assert prior['model_api_calls']==885 and prior['confirmed_tokens']==1974025 and prior['confirmed_plus_retained_reservations']==2274025 and prior['retained_unknown_reservations']==300000
        token={k:v for k,v in prior.items() if 'Rev6_only' not in k and not k.startswith('Rev6_incremental')}
        zero={'calls':0,'confirmed_tokens':0,'confirmed_plus_retained_reservations':0,'unknown_requests':0,'input_cache_hit_rate_if_complete':None,'cached_tokens_reported':0,'cache_telemetry_missing_requests':0}
        token.update(schema='verse-phase2b-rev7-token-summary/v1',historical_Rev3_Rev4_Rev5_Rev6_calls=885,historical_Rev3_Rev4_Rev5_Rev6_tokens=1974025,Rev7_incremental_calls=0,Rev7_incremental_tokens=0,
             by_role_Rev7_only={k:dict(zero) for k in prior['by_role']},by_model_Rev7_only={k:dict(zero) for k in prior['by_model']},production_ledger_created=False,
             reason='No new production request; accepted49dcb6f totals and permanent historical300K reservation remain charged')
    token.update(historical_unknown_requests=1,historical_retained_unknown_reservations=300000,
        Rev7_new_unknown_requests=token['real_unknown_requests']-1,Rev7_new_retained_unknown_reservations=token['retained_unknown_reservations']-300000,
        Rev7_incremental_charged_tokens=token['confirmed_plus_retained_reservations']-2274025,
        historical_unknown_reservation_released=False,qualification_unknown_scope='Rev7 coach plus carried zero-unknown Rev6 E1; cumulative historic unknown remains charged')
    emit('token_summary.json',token)
    acceptance.update(real_model_calls=token['Rev7_incremental_calls'],api_tokens=token['Rev7_incremental_tokens'],
        cumulative_phase2b_real_model_calls=token['model_api_calls'],cumulative_phase2b_confirmed_tokens=token['confirmed_tokens'],
        cumulative_confirmed_plus_retained_reservations=token['confirmed_plus_retained_reservations'],historical_Rev3_Rev4_Rev5_Rev6_tokens_charged_to_unchanged_budget=1974025,
        further_experiment_requires_new_explicit_human_review=True,stop_after_main_push=True,stage1c_authorized=False,verse_full_evolution_authorized=False,
        sealed_test_model_evaluations=0,image_prefetch_processes_started=0,invalid_preexecution_withdrawals=0,
        final_shutdown_verification='final_process_shutdown.json')
    emit('phase2b_acceptance.json',acceptance)
    recoveries=[json.loads((r/'artifact_status_recovery.json').read_text()) for _,r,_,_,_ in runs if (r/'artifact_status_recovery.json').exists()]
    if recoveries:
        acceptance['platform_status_recovery_records']=recoveries
        emit('phase2b_acceptance.json',acceptance)
    emit('swe_extended_compat.json',{'status':'deferred_by_explicit_human_authorization','pool_size':217,'compatibility_evaluations_executed':0,
          'language_compatibility_counts':None,'image_prefetch_started':False,'deferred_until':'Phase2C-0','TB16':'appendix_only','TB_qualified':16,'TB_train':13,'TB_validation':3,
          'sealed_or_expanded_tasks_exposed_to_models':0})
    failed=acceptance.get('failed_gate') or acceptance.get('stop_loss',{}).get('failed_gate')
    for domain in ('swe','imo'):
        path=PUBLIC/('s0_calibration_'+domain+'.json')
        if not path.exists():emit(path.name,{'status':'not_run','reason':'Prior mandatory gate failed: '+str(failed),'planned_questions':10,'completed_questions':0,'metrics':None,'model_api_calls':0,'api_tokens':0,'sealed_tasks_accessed':False})
    if not (PUBLIC/'provider_probes.json').exists():
        emit('provider_probes.json',{'status':'not_run','reason':'Gate2B-0 not passed','models':[{'model':m,'status':'not_probed','calls':0} for m in MODELS]})
        emit('request_bound_recommendations.json',{'status':'not_measured','reason':'No real provider probe','new_families_formal_evolution':'fail_closed'})
    for name,value in {
        'smoke_round_summary.json':{'status':'not_run','reason':'Prior mandatory gate failed: '+str(failed),'rounds':0,'candidates':0,'outer_update_attempts':0,'g1':None,'empty_diff_is_unexecuted_delivery_placeholder':True},
        'smoke_abc_dryrun.json':{'status':'not_run','reason':'No legal real g1 available','semantic_ABC_approval':False},
        'smoke_dual_rail_swap_check.json':{'status':'not_run_for_real_g1','reason':'No legal real g1 available','gate0_synthetic_concurrent_swap_passed':bool(acceptance.get('gate0',{}).get('status')=='passed'),'additional_model_calls':0},
        'phase2c_budget_projection.json':{'status':'not_estimable','reason':'No complete real Stage2/Stage3 workload; API-contract probe spending cannot be used as benchmark evolution cost.','estimated_tokens':None,'estimated_wall_seconds':None,'phase2c_launched':False},
    }.items():
        if not (PUBLIC/name).exists():emit(name,value)
    if not (PUBLIC/'smoke_g.diff').exists():(PUBLIC/'smoke_g.diff').write_bytes(b'')
    diagnostic={'status':acceptance['status'],'failed_gate':failed,'no_automatic_rerun':True,'probe_models':[],
                'archive_evidence':[{'stage':s,'sha256':proof['sha256'],'bytes':proof['bytes'],'members':proof['members'],'all_member_SHA_verified':True} for s,_,_,_,proof in runs]}
    for stage,r,plan,status,proof in runs:
        if stage!='2B-1':continue
        aggregate=read(r,'provider_probes.private.json') or {'models':[]}
        for i,model in enumerate(aggregate['models']):
            report=read(r,(model.get('folder') or ('model-'+str(i)))+'/result/probe_summary.json') or {}
            trace=read(r,(model.get('folder') or ('model-'+str(i)))+'/result/probe_result.json') or {'events':[]}
            errors=[{k:e.get(k) for k in ('tag','channel','error_type','error_message','cause_type','broker_HTTP_status','request_id','request_sha256')} for e in trace['events'] if not e.get('passed')]
            diagnostic['probe_models'].append({'model':model.get('model'),'candidate':model.get('candidate'),'mandatory':model['mandatory'],'planned_dialogs':report.get('planned_dialogs'),
                'result_carried':model.get('result_carried',False),'new_calls':model.get('calls',0),
                'carried_source_result':model if model.get('result_carried') else None,
                'attempted_dialogs':report.get('attempted_dialogs'),'closed_loop_rate':report.get('closed_loop_rate'),
                'censored_by_other_dialog':report.get('standard_dialogs_censored_by_other_dialog'),'long_stress_passed':(report.get('stress_dialog') or {}).get('passed'),
                'failed_dialogs':[{k:d.get(k) for k in ('case','channel','error_type','error_message','planned_turns','attempted_turns','censored_by_other_dialog')} for d in report.get('dialogs',[]) if not d['passed']],
                'call_failures':errors,'full_synthetic_failure_contexts':'private whole-CLI/member-verified worker archive',
                'boundary_summary':report.get('boundaries',[]),'model_group_result':model['passed']})
    emit('failure_diagnostic.json',diagnostic)
    reason=acceptance.get('stop_loss',{}).get('reason') or '全部已授权闸门通过。'
    statuses='；'.join(stage+' '+status for stage,status in acceptance['substage_status'].items())
    probes=json.loads((PUBLIC/'provider_probes.json').read_text());models=probes.get('models',[])
    def shown(value):return '—' if value is None else str(value)
    model_table='\n'.join('| '+shown(m.get('model') or m.get('declared_target'))+' | '+shown(m.get('candidate'))+' | '+shown(m.get('status'))+' | '+shown(m.get('dialogs_completed'))+'/'+shown(m.get('dialog_count_required',m.get('planned_dialogs')))+' | '+shown(m.get('long_stress_passed'))+' | '+('/'.join('通过' if b.get('passed') else '失败' for b in m.get('boundary_summary',[])) or '未测')+' | '+str(m.get('calls',0))+' |' for m in models)
    units=json.loads((PUBLIC/'unit_tests_2b.json').read_text());unit_total=(units.get('legacy_51') or {}).get('tests_run',0)+(units.get('new_86') or {}).get('tests_run',0)
    history=json.loads((PUBLIC/'historical_integrity.json').read_text());carry=json.loads((PUBLIC/'carry_over_decision.json').read_text());solver=probes.get('solver_lock') or {}
    native=json.loads((PUBLIC/'native_flight_audit.json').read_text()) if (PUBLIC/'native_flight_audit.json').exists() else {}
    carry_applied=any(m.get('result_carried') for m in models)
    carry.update(actual_phase1_carry_applied=carry_applied,Gate0_status=acceptance['substage_status']['2B-0']);emit('carry_over_decision.json',carry)
    recovery_note=('2B-1平台官方状态保留为 **FAILED**：原始模型探针和归档上传完成后，终态回调因本轮编排变量覆盖发生 AttributeError。已完整CLI回读、逐成员SHA并核验执行源码，依据原始worker_summary恢复本地回执；独立验收通过，未重跑模型、未修改响应、得分或账本，也未覆盖原OSS状态。见 [artifact_status_recovery.json](artifact_status_recovery.json)。' if recoveries else '')
    calibration_note=''
    if (PUBLIC/'calibration_failure_diagnostic.json').exists():
        failure=json.loads((PUBLIC/'calibration_failure_diagnostic.json').read_text())
        calibration_note=f"2B-2实际在SWE缓存镜像load阶段止损：SWE调用{failure['SWE_model_calls']}、正式判分{failure['SWE_officially_graded']}题；并发IMO仅完成{failure['IMO_completed_agent_responses']}题答案，未判分，消耗{failure['new_stage2_confirmed_tokens']:,}Token。本轮Stage2新增未知为0。镜像源SHA检查已通过，但失败子进程stderr未保留，底层原因无法确定；未将基础设施失败记为模型得分0，未修复重跑。2B-3与Phase2C均未启动，预测保持null。见 [calibration_failure_diagnostic.json](calibration_failure_diagnostic.json)。"
    report=f'''# Phase 2B-Rev7 验收简报

最终状态：**{acceptance['status']}**。{statuses}。原因：{reason}。主力执行器：**{solver.get('model','未进入正式准入')}**。

{recovery_note}

{calibration_note}

本轮新增 **{token['Rev7_incremental_calls']:,} 次调用 / {token['Rev7_incremental_tokens']:,} 确认Token**；结转Rev3–Rev6的885次 / 1,974,025确认Token后，累计 **{token['model_api_calls']:,}次 / {token['confirmed_tokens']:,}确认Token**。累计确认加保守预留 **{token['confirmed_plus_retained_reservations']:,}/20,000,000**。历史未知始终为 **1笔 / 300,000永久预留**，本轮新增未知 **{token['Rev7_new_unknown_requests']}笔 / {token['Rev7_new_retained_unknown_reservations']:,}预留Token**。历史预留未释放、未改判零消耗。子阶段硬上限仍为0 / 4M / 5M / 11M。

五核心文件 codec.py、codec_core.py、native_streaming.py、broker.py、budget.py 与49dcb6f逐字相同。三项批准契约及历史文件冻结，原生工具、LF/Unicode用例、95%门槛和压力要求均未放宽。E1与三家诊断结转资格及实际应用见 [carry_over_decision.json](carry_over_decision.json)；本轮实际应用结转：**{carry_applied}**。教练禁止结转，只能使用Rev7完整新探针。

预算适配位于冻结五文件之外：新前缀的production-ledger.sqlite保留全部历史事件行；使用同一冻结预算器检查本轮活动账本，再将每笔预留持久化到累计账本，完成后才允许供应商调用。所有全局和子阶段准入都计入历史确认、历史未知及本轮在途预留；本轮未知继续阻止同模型新请求。不会修改旧模型ID、伪造占位调用或清空历史。仅由在途预留造成的临时不足进入有界等待，未发起请求便不重试模型。具体行SHA及用量见账本回执和 [token_summary.json](token_summary.json)。

2B-0实际运行 **{unit_total}项测试**，结果 **{units.get('passed')}**（原118项及新增19项，计划总137项）；角色PID1/UID、7对g/h真实重叠、双域并发初始化和三类调用前篡改防护以 [unit_tests_2b.json](unit_tests_2b.json) 的实际回执为准。

| 请求模型 | 角色/候选 | 本轮状态 | 标准闭环 | 12轮压力 | 4K/16K/32K | 本轮调用 |
| --- | --- | --- | --- | --- | --- | --- |
{model_table}

教练调度参数为标准对话并发2、全局最小派发间隔2秒、标准套件结束后冷却30秒再启动压力对话；零重试。实际派发与冷却核验见 [provider_probes.json](provider_probes.json)。E1/E2及三家跨家族候选的结转与跳过均明确标注，历史观测不重复计为本轮调用。三家维持fail_closed_pending_human_review。

本轮原生实流审计：请求记录{native.get('requests_verified',0)}、完整响应{native.get('responses_observed',0)}、缺失响应{native.get('provider_responses_missing',0)}；结果为{native.get('status','not_run')}。JSON包含当前与历史结转证据的独立标注，不将旧教练429计为本轮故障，也不把任何缺失响应当作成功。保真诊断见 [argument_fidelity_diagnostic.json](argument_fidelity_diagnostic.json)，未修响应、未重判分。

仅2B-1合格后运行SWE10与IMO10双域净空标定，最多两路域流水线并发，按每题独立episode ID记账；两域均须非0、非饱和，IMO合法标签率100%，且零新增基础设施/协议故障。只有2B-2通过后，才运行单轮3训练+3验证、1个h候选及1次g自更新；训练补选只允许冻结的首批3题全对触发。教练相邻派发至少1秒，完整g差异（即使0字节）、静态/ABC与双域0调用并发SWAP按实际产物记录。未运行的分数与预算预测保持not_run/null。

所有任务仅用Nebula CPU12 / 24GiB / GPU0。SWE217继续延后且无预取，TB16仅附录；Stage1C、Phase2C全量进化、封存集模型评测均未启动。已完成的真实成本及预测见对应JSON，不用合成探针冒充进化成本。

历史核验覆盖 **{history['historical_Git_files_verified']}份基线Git文件、{history['all_old_metadata_rows_verified']}条旧OSS元数据**。884早期对象及Rev2–Rev5封存归档全量size/ETag/LastModified比对并回读固定3样本；Rev6三份归档以及本轮全部新归档全量CLI回读并逐成员SHA验证。任何元数据漂移触发全字节回退并fail-closed。重型副本经验证后清理，仅保留源码和轻量回执，LOG.md只追加。

证据：[验收](phase2b_acceptance.json)、[结转](carry_over_decision.json)、[请求预留](request_bound_recommendations.json)、[实流](native_flight_audit.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[完整g改动](smoke_g.diff)、[预算](token_summary.json)、[Phase2C预测](phase2c_budget_projection.json)、[历史](historical_integrity.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json)、[停机](final_process_shutdown.json)。推送main并核验远端SHA后停止，等待人工审阅。
'''
    (PUBLIC/'PHASE2B_REV7_REPORT.md').write_text(report)
    print(json.dumps({'terminal_reports_written':True,'status':acceptance['status'],'new_calls':token['Rev7_incremental_calls'],'new_tokens':token['Rev7_incremental_tokens'],'cumulative_tokens':token['confirmed_tokens'],'charged_tokens':token['confirmed_plus_retained_reservations']}))


if __name__=='__main__':terminal_reports()
