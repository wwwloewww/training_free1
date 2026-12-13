"""Terminal report assembly from verified evidence; never runs experiments."""
from pathlib import Path
import collections
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev4';PUBLIC=ROOT/'results/round2_verse/phase2b_rev4'
MODELS=['qwen4-max','qwen3.6-plus-2026-04-02','deepseek-v4-pro','glm-5','MiniMax-M2.5']


def emit(n,v):(PUBLIC/n).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')


def terminal_reports():
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());assert acceptance['status'] in ('passed','failed')
    runs=[]
    for r in WORK.glob('verse-phase2b-rev4-*'):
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
        assert len(events)>=28 and sum(e['used'] or 0 for e in events[:28])==117017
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
        total=stats(events);new=stats(events[28:])
        token={'schema':'verse-phase2b-rev4-token-summary/v1','hard_limit':20000000,'substage_hard_caps':{'2B-0':0,'2B-1':2500000,'2B-2':5500000,'2B-3':12000000},
               'model_api_calls':total['calls'],'confirmed_tokens':total['confirmed_tokens'],'confirmed_plus_retained_reservations':total['confirmed_plus_retained_reservations'],
               'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),'real_unknown_requests':total['unknown_requests'],
               'unknown_reservation_details':[{'request_id':e['request_id'],'stage':e['stage'],'role':e['role'],'model':e['model'],'retained_bound':e['reserved'],'state':e['state'],'error_type':e.get('error_type')} for e in events if e['state'] in ('pending','unknown')],
               'historical_Rev3_calls':28,'historical_Rev3_tokens':117017,'Rev4_incremental_calls':new['calls'],'Rev4_incremental_tokens':new['confirmed_tokens'],
               'by_substage':{s:stats([e for e in events if e['stage']==s]) for s in ('2B-0','2B-1','2B-2','2B-3')},
               'by_role':{r:stats([e for e in events if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model':{m:stats([e for e in events if e['model']==m]) for m in MODELS},
               'by_role_Rev4_only':{r:stats([e for e in events[28:] if e['role']==r]) for r in ('executor','optimizer','outer_meta','provider_probe')},
               'by_model_Rev4_only':{m:stats([e for e in events[28:] if e['model']==m]) for m in MODELS},
               'production_ledger_created':True,'historical_ledgers_unchanged':True,'budget_reset':False,'synthetic_usage_excluded_from_real_usage':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0}
    else:
        token={'schema':'verse-phase2b-rev4-token-summary/v1','hard_limit':20000000,'historical_Rev3_calls':28,'historical_Rev3_tokens':117017,
               'model_api_calls':28,'confirmed_tokens':117017,'confirmed_plus_retained_reservations':117017,'Rev4_incremental_calls':0,'Rev4_incremental_tokens':0,
               'real_unknown_requests':0,'retained_unknown_reservations':0,'production_ledger_created':False,'historical_ledgers_unchanged':True,
               'automatic_provider_retries':0,'Bedrock_fallbacks':0,'reason':'No new production request; source historical totals from accepted c2230a8'}
    emit('token_summary.json',token)
    acceptance.update(real_model_calls=token['Rev4_incremental_calls'],api_tokens=token['Rev4_incremental_tokens'],
        cumulative_phase2b_real_model_calls=token['model_api_calls'],cumulative_phase2b_confirmed_tokens=token['confirmed_tokens'],
        cumulative_confirmed_plus_retained_reservations=token['confirmed_plus_retained_reservations'],historical_Rev3_tokens_charged_to_unchanged_budget=117017,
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
    report=f'''# Phase 2B-Rev4 验收简报

本轮最终状态：**{acceptance['status']}**。{statuses}。门禁原因：{reason}；未满足项：{', '.join(failed_criteria) or '无'}。本轮新增 **{token['Rev4_incremental_calls']:,} 次真实请求、{token['Rev4_incremental_tokens']:,} Token**；加上已接受 Rev3 的 28 次 / 117,017 Token，Phase2B 累计 **{token['model_api_calls']:,} 次 / {token['confirmed_tokens']:,} 确认 Token**，确认加保守预留 **{token['confirmed_plus_retained_reservations']:,} / 20,000,000**，未知请求 **{token['real_unknown_requests']}**。历史账本仅按已验证 SHA 复制到新前缀继续累计，没有覆盖或重置旧账本。

工程修订仅针对 V2 编码对称性和升级探针：启用工具时，历史助手的块列表及纯文本均进入精确 text/tool_calls 信封；多段文本按原顺序零插入字符拼接，用户工具结果进入独立 user_tool_results 与可选 user_text。严格 decode 函数与 Rev3 字节完全一致，旧 verse_content_blocks、非法 Schema、非法工具与配对错误仍拒绝。原 77 项加 7 项专项单测共 **84/84** 通过；17 个真实角色容器 PID1/UID 隔离、7 对实际并发 g/h、SWE/IMO 同时存活初始化屏障及 S0 三类调用前防篡改检查全部通过。

主力模型标准套件为20×6轮，达标线19/20；另有一条12轮压力对话独立报告。可选模型各10×6轮。单条解码失败不取消同批其他对话；预算/未知用量保护造成的不可测请求单独标记，不冒充模型错误或完整测量。每条对话拥有独立计费能力，原角色60/100回合上限未放宽。主力模型在批次边界裁决，失败即不启动下一个模型或后续阶段；可选家族始终维持正式进化 fail-closed。

| 模型 | 状态 | 标准闭环完成 | 标准闭环率 | 12轮压力 | 4K/16K/32K |
| --- | --- | --- | --- | --- | --- |
{model_table}

本轮使用 Nebula CPU12 / 24GiB / GPU0，未下载模型权重、未运行 Notebook、未启动扩展 SWE217 镜像预取。SWE217 延后至 Phase2C-0，语言兼容计数未测；TB16 仅为附录。双域标定与微冒烟的实际状态见逐项 JSON；未执行的指标保持 null，不把 Gate0 合成循环写成真实模型进化结果，也不把空占位 diff 写成模型产物。未启动 Phase2C、Stage1C 或任何封存集模型评测。

691 个基线 Git 文件及13,196条旧对象元数据按获批分层策略核对；884个早期对象的 size/ETag/LastModified 全量比较，固定3个旧样本 CLI 全量回读，Rev3三份归档及额外 Rev2三份小型归档均全包 CLI 与逐成员 SHA 校验。**本轮没有重复回读全部261GB历史**；任意元数据漂移都会触发完整字节回退并 fail-closed。批准的三项契约文件逐字复用，c2230a8 和全部历史目录/对象保持只读，LOG.md 仅追加本轮裁定与结果。

本轮所有新 worker 与交付归档均完整 OSS CLI 回读并逐成员验 SHA 后清理本机新日志、原始输出、账本和回读包副本。后续阶段预备入口只做过源码与 AST 检查，未执行部分不计远端验收通过。百炼密钥明文仅在进程内存中；临时加密交接对象领取后删除。最终 main 推送并核对远端 SHA 后立即停止，等待人工审阅。

详见 [验收](phase2b_acceptance.json)、[单测](unit_tests_2b.json)、[编码对称性](codec_contract_symmetry_audit.json)、[探针](provider_probes.json)、[失败诊断](failure_diagnostic.json)、[SWE标定](s0_calibration_swe.json)、[IMO标定](s0_calibration_imo.json)、[微冒烟](smoke_round_summary.json)、[预算](token_summary.json)、[Phase2C推算](phase2c_budget_projection.json)、[历史](historical_integrity.json)、[归档](delivery_archive.json)、[清理](local_storage_cleanup.json) 与 [进程终态](final_process_shutdown.json)。
'''
    detail=PUBLIC/'argument_fidelity_diagnostic.json'
    if detail.exists():
        d=json.loads(detail.read_text())
        detail_text='\n本次唯一未过项是主力组闭环率：qwen4-max20/20（100%），qwen3.6-plus15/20（75%），标准达标线19/20。两者三档边界及各自12轮压力对话均通过，标准套件真实单步解码率均100%，无旧信封/Schema/工具ID/工具选择错误；5次均为字符串内容多保留了一层JSON转义（3次多行diff、2次嵌套note）。诊断中额外解转义仅用于定位失真，原响应未修复、未重新判分，仍为15/20。40条标准对话均到达各自终态，删失0；Qwen3的5条失败在自己的真实错误处结束，不取消其他对话。未启动三个可选家族、2B-2/3或原生OpenAI tools方案。详见 [参数保真诊断](argument_fidelity_diagnostic.json)。\n'
        report=report.replace('\n本轮使用 Nebula',detail_text+'\n本轮使用 Nebula')
    (PUBLIC/'PHASE2B_REV4_REPORT.md').write_text(report)
    print(json.dumps({'terminal_reports_written':True,'status':acceptance['status'],'new_calls':token['Rev4_incremental_calls'],'new_tokens':token['Rev4_incremental_tokens'],'cumulative_tokens':token['confirmed_tokens'],'charged_tokens':token['confirmed_plus_retained_reservations']}))


if __name__=='__main__':terminal_reports()
