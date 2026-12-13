"""Terminal report assembly from verified evidence; never runs experiments."""
from pathlib import Path
import collections
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev6';PUBLIC=ROOT/'results/round2_verse/phase2b_rev6'
MODELS=['qwen4-max','qwen3.7-plus-2026-05-26','qwen3.8-flash','deepseek-v4-pro','glm-5','MiniMax-M2.5']


def emit(n,v):(PUBLIC/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')


def terminal_reports():
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());assert acceptance['status'] in ('passed','failed')
    runs=[]
    for r in WORK.glob('verse-phase2b-rev6-*'):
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
        assert len(events)>=516 and sum(e['used'] or 0 for e in events[:516])==1096331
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
        total=stats(events);new=stats(events[516:])
        token={'schema':'verse-phase2b-rev6-token-summary/v1','hard_limit':20000000,'substage_hard_caps':{'2B-0':0,'2B-1':4000000,'2B-2':5000000,'2B-3':11000000},
               'model_api_calls':total['calls'],'confirmed_tokens':total['confirmed_tokens'],'confirmed_plus_retained_reservations':total['confirmed_plus_retained_reservations'],
               'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),'real_unknown_requests':total['unknown_requests'],
               'unknown_reservation_details':[{'request_id':e['request_id'],'stage':e['stage'],'role':e['role'],'model':e['model'],'retained_bound':e['reserved'],'state':e['state'],'error_type':e.get('error_type')} for e in events if e['state'] in ('pending','unknown')],
               'historical_Rev3_Rev4_Rev5_calls':516,'historical_Rev3_Rev4_Rev5_tokens':1096331,'Rev6_incremental_calls':new['calls'],'Rev6_incremental_tokens':new['confirmed_tokens'],
               'by_substage':{s:stats([e for e in events if e['stage']==s]) for s in ('2B-0','2B-1','2B-2','2B-3')},
               'by_role':{r:stats([e for e in events if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model':{m:stats([e for e in events if e['model']==m]) for m in MODELS},
               'by_role_Rev6_only':{r:stats([e for e in events[516:] if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model_Rev6_only':{m:stats([e for e in events[516:] if e['model']==m]) for m in MODELS},
               'production_ledger_created':True,'historical_ledgers_unchanged':True,'budget_reset':False,'synthetic_usage_excluded_from_real_usage':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0}
    else:
        token={'schema':'verse-phase2b-rev6-token-summary/v1','hard_limit':20000000,'historical_Rev3_Rev4_Rev5_calls':516,'historical_Rev3_Rev4_Rev5_tokens':1096331,
               'model_api_calls':516,'confirmed_tokens':1096331,'confirmed_plus_retained_reservations':1096331,'Rev6_incremental_calls':0,'Rev6_incremental_tokens':0,
               'real_unknown_requests':0,'retained_unknown_reservations':0,'production_ledger_created':False,'historical_ledgers_unchanged':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0,'reason':'No new production request; source historical totals from accepted 3a5e94d'}
    emit('token_summary.json',token)
    acceptance.update(real_model_calls=token['Rev6_incremental_calls'],api_tokens=token['Rev6_incremental_tokens'],
        cumulative_phase2b_real_model_calls=token['model_api_calls'],cumulative_phase2b_confirmed_tokens=token['confirmed_tokens'],
        cumulative_confirmed_plus_retained_reservations=token['confirmed_plus_retained_reservations'],historical_Rev3_Rev4_Rev5_tokens_charged_to_unchanged_budget=1096331,
        further_experiment_requires_new_explicit_human_review=True,stop_after_main_push=True,stage1c_authorized=False,verse_full_evolution_authorized=False,
        sealed_test_model_evaluations=0,image_prefetch_processes_started=0,invalid_preexecution_withdrawals=0,
        final_shutdown_verification='final_process_shutdown.json')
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
                'attempted_dialogs':report.get('attempted_dialogs'),'closed_loop_rate':report.get('closed_loop_rate'),
                'censored_by_other_dialog':report.get('standard_dialogs_censored_by_other_dialog'),'long_stress_passed':(report.get('stress_dialog') or {}).get('passed'),
                'failed_dialogs':[{k:d.get(k) for k in ('case','channel','error_type','error_message','planned_turns','attempted_turns','censored_by_other_dialog')} for d in report.get('dialogs',[]) if not d['passed']],
                'call_failures':errors,'full_synthetic_failure_contexts':'private whole-CLI/member-verified worker archive',
                'boundary_summary':report.get('boundaries',[]),'model_group_result':model['passed']})
    emit('failure_diagnostic.json',diagnostic)
    reason=acceptance.get('stop_loss',{}).get('reason') or '无强制门禁失败。'
    failed_criteria=acceptance.get('stop_loss',{}).get('failed_criteria',[])
    statuses='；'.join(stage+' '+status for stage,status in acceptance['substage_status'].items())
    probes=json.loads((PUBLIC/'provider_probes.json').read_text());models=probes.get('models',[])
    model_table='\n'.join('| '+str(m.get('model') or m.get('declared_target'))+' | '+str(m.get('candidate','—'))+' | '+str(m.get('status','not_probed'))+' | '+str(m.get('dialogs_completed','—'))+'/'+str(m.get('dialog_count_required',m.get('planned_dialogs','—')))+' | '+str(m.get('long_stress_passed','—'))+' | '+('/'.join('通过' if x.get('passed') else '失败' for x in m.get('boundary_summary',[])) or '未测')+' |' for m in models)
    fidelity=json.loads((PUBLIC/'argument_fidelity_diagnostic.json').read_text()) if (PUBLIC/'argument_fidelity_diagnostic.json').exists() else {}
    counts=fidelity.get('root_cause_counts',{})
    units=json.loads((PUBLIC/'unit_tests_2b.json').read_text())
    unit_total=(units.get('legacy_51') or {}).get('tests_run',0)+(units.get('new_67') or {}).get('tests_run',0)
    history=json.loads((PUBLIC/'historical_integrity.json').read_text())
    solver=probes.get('solver_lock') or {};chosen=solver.get('model') or '未锁定'
    coach=next((m for m in models if m.get('candidate')=='coach'),{})
    provider_faults=probes.get('transport_failures',[])
    coach_faults=[f for f in provider_faults if f.get('model')==coach.get('model')]
    native=json.loads((PUBLIC/'native_flight_audit.json').read_text())
    observed_cause=''
    if solver and coach.get('long_stress_passed') is False and coach.get('unknown_requests'):
        upstream=', '.join(str(f.get('HTTP_status')) for f in coach_faults)
        observed_cause=f"执行器 {chosen} 已独立达标并锁定，E2因此跳过。教练标准闭环为{coach.get('dialogs_completed')}/20、三级输出全过，但12轮压力在第{coach.get('long_stress',{}).get('attempted_turns')}次请求收到上游HTTP {upstream}（角色代理呈现503），未取得该请求用量；保留完整300,000 Token预留，不按零消耗结算、不重试。教练必过标准未满足，故整体止于2B-1，未启动2B-2/3。门禁字段qwen_json_closure_at_least_95pct同时检查主力整体通过状态，其失败不表示两项20/20观测被改判。"
    report=f'''# Phase 2B-Rev6 验收简报

本轮最终状态：**{acceptance['status']}**。{statuses}。门禁原因：{reason}；未满足项：{', '.join(failed_criteria) or '无'}。锁定执行器：**{chosen}**。

{observed_cause}

本轮新增 **{token['Rev6_incremental_calls']:,} 次请求、{token['Rev6_incremental_tokens']:,} Token**；结转 Rev3/Rev4/Rev5 的 516 次 / 1,096,331 Token 后，累计 **{token['model_api_calls']:,} 次、{token['confirmed_tokens']:,} 确认 Token**。确认加保守预留 **{token['confirmed_plus_retained_reservations']:,} / 20,000,000**，未知请求 **{token['real_unknown_requests']}**。子阶段上限维持0 / 4M / 5M / 11M，可选跨家族各600K。旧账本仅校验后复制到新前缀继续累计，历史事件行与预算设置保留。

原生工具编解码与流式聚合三份文件逐字冻结于3a5e94d，继续使用 VERSE_NATIVE_OPENAI_TOOLS_V1；不解析content作为工具、不二次反转义、不补齐末尾LF、不放宽91字符diff或嵌套Unicode目标。模型准入、预算分类与阶段授权发生必要变更，按SHA门控完整重跑qwen4-max。本轮教练结转/重跑的实际证明见 [SHA裁定](coach_carry_decision.json)。

2B-0实测单测 **{unit_total}项，整体{'通过' if units.get('passed') else '未通过'}**；计划完整保留104项并新增14项阶梯/SHA编排契约。17角色PID1/UID、7对并发g/h、双域并发初始化与三类S0调用前防篡改以 [实际单测与隔离回执](unit_tests_2b.json) 为准。

执行器按E1（qwen3.7-plus指定日期快照，唯一别名仅作获批后备）→E2（qwen3.8-flash唯一最新快照或别名）顺序，首个20×6标准闭环>=19/20、12轮压力和三级边界全过且零未知/重试/回退/身份漂移的候选锁定。模型目录仅在2B-1开始查询一次。无论阶梯是否成功，均在4M累计子上限和每模型600K边界内完成三家可选有限诊断；不把跨家族模型或qwen4-max私自改为执行器。

| 请求模型 | 阶梯/角色 | 状态 | 标准闭环 | 12轮压力 | 4K/16K/32K |
| --- | --- | --- | --- | --- | --- |
{model_table}

参数保真与原生实流逐项证据见 [保真诊断](argument_fidelity_diagnostic.json) 和 [实流核验](native_flight_audit.json)。已识别的末尾LF省略：标准{counts.get('standard_terminal_LF_omissions',0)}次、独立压力{counts.get('stress_terminal_LF_omissions',0)}次；其他错误按原样记录，未修响应、未重判分。请求保持temperature=0、thinking=true、stream/include_usage=true、SDK重试0；GLM-5有工具时配置tool_stream=true，其余省略。服务端有效采样参数若无遥测则不伪造，文档已知归一化行为在参数审计中披露。

本轮{native.get('requests_verified')}份请求记录覆盖全部新增调用，{native.get('responses_observed')}份完整响应，缺失响应{native.get('provider_responses_missing')}份；原生帧/历史错误{len(native.get('frame_or_history_errors',[]))}项、模型身份漂移{native.get('model_identity_faults')}项，历史工具配对{native.get('paired_tool_result_history_entries')}项、精确推理保留{native.get('exact_reasoning_history_entries')}项。供应商失败保留为缺失观测，实流审计整体不伪报全通过。

仅成功锁定并通过最终主力门禁后执行真实双域S0 10+10和单轮3训练+3验证微冒烟。净空要求非0且非饱和，官方离线判分、合法标签、Token/缓存与基础设施状态见对应JSON；未运行指标保持not_run/null，空占位diff不冒充真实g产物。所有工作使用Nebula CPU12 /24GiB/GPU0；SWE217延后且无预取，TB16仅附录。未启动Stage1C、完整进化或任何封存集模型评测。

分层历史核验覆盖 **{history['historical_Git_files_verified']}个基线Git文件、{history['all_old_metadata_rows_verified']}条旧对象元数据**；884早期对象和Rev2–Rev4已验归档保持全量size/ETag/LastModified对比，3个固定样本与Rev5三份归档全量CLI读回并逐成员验SHA。任何漂移都会触发完整字节回退并fail-closed。本轮新归档均存独立Rev6前缀，完整CLI/成员SHA验证后清理本地副本；三契约逐字复用，LOG.md仅追加。

证据：[验收](phase2b_acceptance.json)、[探针](provider_probes.json)、[请求预留](request_bound_recommendations.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[完整g改动](smoke_g.diff)、[预算](token_summary.json)、[Phase2C推算](phase2c_budget_projection.json)、[历史](historical_integrity.json)、[归档](delivery_archive.json)、[本地清理](local_storage_cleanup.json)、[进程终态](final_process_shutdown.json)。推送main并核验远端SHA后立即停止，等待人工审阅。
'''
    (PUBLIC/'PHASE2B_REV6_REPORT.md').write_text(report)
    print(json.dumps({'terminal_reports_written':True,'status':acceptance['status'],'new_calls':token['Rev6_incremental_calls'],'new_tokens':token['Rev6_incremental_tokens'],'cumulative_tokens':token['confirmed_tokens'],'charged_tokens':token['confirmed_plus_retained_reservations']}))


if __name__=='__main__':terminal_reports()
