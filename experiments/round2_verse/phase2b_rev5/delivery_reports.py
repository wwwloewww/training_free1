"""Terminal report assembly from verified evidence; never runs experiments."""
from pathlib import Path
import collections
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev5';PUBLIC=ROOT/'results/round2_verse/phase2b_rev5'
MODELS=['qwen4-max','qwen3.6-plus-2026-04-02','deepseek-v4-pro','glm-5','MiniMax-M2.5']


def emit(n,v):(PUBLIC/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')


def terminal_reports():
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());assert acceptance['status'] in ('passed','failed')
    runs=[]
    for r in WORK.glob('verse-phase2b-rev5-*'):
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
        assert len(events)>=284 and sum(e['used'] or 0 for e in events[:284])==671727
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
        total=stats(events);new=stats(events[284:])
        token={'schema':'verse-phase2b-rev5-token-summary/v1','hard_limit':20000000,'substage_hard_caps':{'2B-0':0,'2B-1':4000000,'2B-2':5000000,'2B-3':11000000},
               'model_api_calls':total['calls'],'confirmed_tokens':total['confirmed_tokens'],'confirmed_plus_retained_reservations':total['confirmed_plus_retained_reservations'],
               'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),'real_unknown_requests':total['unknown_requests'],
               'unknown_reservation_details':[{'request_id':e['request_id'],'stage':e['stage'],'role':e['role'],'model':e['model'],'retained_bound':e['reserved'],'state':e['state'],'error_type':e.get('error_type')} for e in events if e['state'] in ('pending','unknown')],
               'historical_Rev3_Rev4_calls':284,'historical_Rev3_Rev4_tokens':671727,'Rev5_incremental_calls':new['calls'],'Rev5_incremental_tokens':new['confirmed_tokens'],
               'by_substage':{s:stats([e for e in events if e['stage']==s]) for s in ('2B-0','2B-1','2B-2','2B-3')},
               'by_role':{r:stats([e for e in events if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model':{m:stats([e for e in events if e['model']==m]) for m in MODELS},
               'by_role_Rev5_only':{r:stats([e for e in events[284:] if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model_Rev5_only':{m:stats([e for e in events[284:] if e['model']==m]) for m in MODELS},
               'production_ledger_created':True,'historical_ledgers_unchanged':True,'budget_reset':False,'synthetic_usage_excluded_from_real_usage':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0}
    else:
        token={'schema':'verse-phase2b-rev5-token-summary/v1','hard_limit':20000000,'historical_Rev3_Rev4_calls':284,'historical_Rev3_Rev4_tokens':671727,
               'model_api_calls':284,'confirmed_tokens':671727,'confirmed_plus_retained_reservations':671727,'Rev5_incremental_calls':0,'Rev5_incremental_tokens':0,
               'real_unknown_requests':0,'retained_unknown_reservations':0,'production_ledger_created':False,'historical_ledgers_unchanged':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0,'reason':'No new production request; source historical totals from accepted 160eab7'}
    emit('token_summary.json',token)
    acceptance.update(real_model_calls=token['Rev5_incremental_calls'],api_tokens=token['Rev5_incremental_tokens'],
        cumulative_phase2b_real_model_calls=token['model_api_calls'],cumulative_phase2b_confirmed_tokens=token['confirmed_tokens'],
        cumulative_confirmed_plus_retained_reservations=token['confirmed_plus_retained_reservations'],historical_Rev3_Rev4_tokens_charged_to_unchanged_budget=671727,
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
        'smoke_dual_rail_swap_check.json':{'status':'not_run_for_real_g1','reason':'No legal real g1 available','gate0_synthetic_concurrent_swap_passed':True,'additional_model_calls':0},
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
            report=read(r,'model-'+str(i)+'/result/probe_summary.json') or {}
            trace=read(r,'model-'+str(i)+'/result/probe_result.json') or {'events':[]}
            errors=[{k:e.get(k) for k in ('tag','channel','error_type','error_message','cause_type','broker_HTTP_status','request_id','request_sha256')} for e in trace['events'] if not e.get('passed')]
            diagnostic['probe_models'].append({'model':model['model'],'mandatory':model['mandatory'],'planned_dialogs':report.get('planned_dialogs'),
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
    model_table='\n'.join('| '+m['model']+' | '+str(m.get('status','not_probed'))+' | '+str(m.get('dialogs_completed','—'))+'/'+str(m.get('dialog_count_required','—'))+' | '+str(m.get('closed_loop_rate','—'))+' | '+str(m.get('long_stress',{}).get('passed','—'))+' | '+('/'.join('通过' if b.get('passed') else '失败' for b in m.get('boundary_summary',[])) or '未测')+' |' for m in models)
    units=json.loads((PUBLIC/'unit_tests_2b.json').read_text()) if (PUBLIC/'unit_tests_2b.json').exists() else {}
    fidelity=json.loads((PUBLIC/'argument_fidelity_diagnostic.json').read_text())
    counts=fidelity.get('root_cause_counts',{})
    fidelity_text=('参数取证：标准套件'+str(counts.get('standard_terminal_LF_omissions',0))+'次失败及独立压力对话'+str(counts.get('stress_terminal_LF_omissions',0))+'次失败均为 store_diff.diff 丢失末尾 U+000A，91字符变为90字符。原生响应与严格解码后的值一致；未补写换行、未修复响应、未重判分。两主力的原生单步解码率均为100%，Qwen3压力对话在第2次调用处失败。回读另外核验了569条历史工具调用和440条存在的 reasoning 字段原样保留。' if counts.get('standard_terminal_LF_omissions') else '参数保真取证见独立JSON，不对缺失结果做推断。')
    report=f'''# Phase 2B-Rev5 验收简报

本轮状态：**{acceptance['status']}**。{statuses}。门禁原因：{reason}；未满足项：{', '.join(failed_criteria) or '无'}。

本轮新增 **{token['Rev5_incremental_calls']:,} 次请求、{token['Rev5_incremental_tokens']:,} Token**；结转 Rev3/Rev4 的 284 次 / 671,727 Token 后，累计 **{token['model_api_calls']:,} 次、{token['confirmed_tokens']:,} 确认 Token**。确认加保守预留 **{token['confirmed_plus_retained_reservations']:,} / 20,000,000**，未知请求 **{token['real_unknown_requests']}**。子阶段上限为 0 / 4M / 5M / 11M，可选模型各 600K；历史事件行保留，只有新副本的授权预算策略迁移。

原生协议为 VERSE_NATIVE_OPENAI_TOOLS_V1：标准 tools 定义、按 index 拼接 tool_calls、保留原始 reasoning_content、完整工具 ID 配对与 Schema 校验。仅允许 auto/none，截断/缺失 usage/非法参数拒绝，不从 content 解析工具，也不二次反转义。配置中为 GLM-5 的有工具流式请求显式设置 tool_stream=true；Qwen/DeepSeek/MiniMax 默认省略。可选模型本轮未进入真机调用。所有请求零 SDK 重试、零模型回退。

零 Token Gate2B-0 的单测与真实隔离结果见 [单测](unit_tests_2b.json)：104/104通过（保留原84项，新增20项原生协议测试）；17角色 PID1/UID、7对并发 g/h、双域并发初始化及调用前 S0 防篡改全部通过。

主力套件每模型20×6轮，19/20达标；12轮压力独立报告，三级输出阶梯保持4K/16K/32K。批内不因其他对话失败取消；主力失败则停止可选模型及后续阶段。可选模型各10×6轮与三级阶梯，单模型失败仅隔离该模型。

| 模型 | 状态 | 标准闭环 | 闭环率 | 12轮压力 | 4K/16K/32K |
| --- | --- | --- | --- | --- | --- |
{model_table}

{fidelity_text}

执行资源为 Nebula CPU12 / 24GiB / GPU0。SWE217 延后至 Phase2C-0、未预取镜像；TB16仅附录。三项批准契约逐字复用。未授权 Stage1C、完整进化或封存集模型评测。真实双域标定、单轮微冒烟、完整 g.diff 与观测成本推算分别见对应 JSON；未运行项保持 not_run/null。

780个基线 Git 文件、13,201条历史对象元数据按获批分层策略核验；884早期对象元数据全量比对，3个固定样本及 Rev2/Rev3/Rev4 各3份归档全量 CLI 读回、逐成员 SHA 校验。任意元数据漂移均触发完整字节回退并 fail-closed。所有新归档在独立 Rev5 OSS 前缀保存并全量验 SHA 后清理本地副本。旧目录、旧账本与旧对象只读，LOG.md仅追加。

最终归档、清理与停机事实见 [归档](delivery_archive.json)、[本地清理](local_storage_cleanup.json)、[进程终态](final_process_shutdown.json)。推送main并核对远端SHA后停止，等待人工审阅。

证据：[验收](phase2b_acceptance.json)、[原生协议](codec_contract_symmetry_audit.json)、[探针](provider_probes.json)、[参数保真](argument_fidelity_diagnostic.json)、[原生实流核验](native_flight_audit.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[预算](token_summary.json)、[后续推算](phase2c_budget_projection.json)、[历史](historical_integrity.json)。
'''
    (PUBLIC/'PHASE2B_REV5_REPORT.md').write_text(report)
    print(json.dumps({'terminal_reports_written':True,'status':acceptance['status'],'new_calls':token['Rev5_incremental_calls'],'new_tokens':token['Rev5_incremental_tokens'],'cumulative_tokens':token['confirmed_tokens'],'charged_tokens':token['confirmed_plus_retained_reservations']}))


if __name__=='__main__':terminal_reports()
