"""Terminal Rev8 metadata reports; no benchmark or model execution on Mac."""
from pathlib import Path
import hashlib
import json

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'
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
    for r in WORK.glob('verse-phase2b-rev8-resume-*'):
        if not (r/'task.json').exists():continue
        if (r/'preexecution-withdrawal-verified.json').exists():
            withdrawal=json.loads((r/'preexecution-withdrawal-verified.json').read_text());assert withdrawal['status']=='withdrawn_verified_terminal';continue
        p=json.loads((r/'plan.json').read_text());s=json.loads((r/'latest-status.json').read_text());proof=json.loads((r/'cli_verified_receipt.json').read_text());assert s['terminal'] and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified'];runs.append((p.get('stage','2B-0'),r,s,proof))
    runs.sort();ledgers=[verified(r,'ledger_export.json') for _,r,_,_ in runs];ledgers=[x for x in ledgers if x is not None]
    baseline=json.loads((ROOT/'results/round2_verse/phase2b_rev8/token_summary.json').read_text());assert (baseline['model_api_calls'],baseline['confirmed_tokens'],baseline['confirmed_plus_retained_reservations'])==(1235,5840709,6140709)
    if ledgers:
        ledger=ledgers[-1];events=ledger['events'];assert not ledger['simulation_only'];old=stats(events[:1235]);assert (old['calls'],old['confirmed_tokens'],old['confirmed_plus_retained_reservations'],old['unknown_requests'])==(1235,5840709,6140709,1)
        total=stats(events);new=stats(events[1235:]);models=sorted({e['model'] for e in events});roles=sorted({e['role'] for e in events})
        token={'model_api_calls':total['calls'],'confirmed_tokens':total['confirmed_tokens'],'confirmed_plus_retained_reservations':total['confirmed_plus_retained_reservations'],'real_unknown_requests':total['unknown_requests'],'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),
            'unknown_reservation_details':[{k:e.get(k) for k in ('request_id','stage','role','model','reserved','state','error_type')} for e in events if e['state'] in ('pending','unknown')],
            'by_substage':{s:stats([e for e in events if e['stage']==s]) for s in ('2B-0','2B-1','2B-2','2B-3')},'by_role':{r:stats([e for e in events if e['role']==r]) for r in roles},'by_model':{m:stats([e for e in events if e['model']==m]) for m in models},
            'by_role_Rev8Resume_only':{r:stats([e for e in events[1235:] if e['role']==r]) for r in roles},'by_model_Rev8Resume_only':{m:stats([e for e in events[1235:] if e['model']==m]) for m in models},'production_ledger_created':True}
    else:
        token={k:v for k,v in baseline.items() if k in ('model_api_calls','confirmed_tokens','confirmed_plus_retained_reservations','real_unknown_requests','retained_unknown_reservations','unknown_reservation_details','by_substage','by_role','by_model')};new=stats([]);token.update(by_role_Rev8Resume_only={r:stats([]) for r in baseline['by_role']},by_model_Rev8Resume_only={m:stats([]) for m in baseline['by_model']},production_ledger_created=False)
    token.update(schema='verse-phase2b-rev8-resume-token-summary/v1',hard_limit=20000000,substage_hard_caps=json.loads((ROOT/'experiments/round2_verse/phase2b_rev8_resume/config.json').read_text())['substage_token_caps'],historical_Rev3_through_Rev8_calls=1235,historical_Rev3_through_Rev8_confirmed_tokens=5840709,historical_charged_tokens=6140709,
        historical_unknown_requests=1,historical_retained_unknown_reservations=300000,historical_unknown_reservation_released=False,historical_rows_unchanged=True,budget_reset=False,
        Rev8Resume_incremental_calls=new['calls'],Rev8Resume_incremental_tokens=new['confirmed_tokens'],Rev8Resume_incremental_charged_tokens=new['confirmed_plus_retained_reservations'],Rev8Resume_new_unknown_requests=new['unknown_requests'],Rev8Resume_new_retained_unknown_reservations=token['retained_unknown_reservations']-300000,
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
    emit('engine_reaping_preflight.json',json.loads((PUBLIC/'engine_reaping_preflight.json').read_text()) if (PUBLIC/'engine_reaping_preflight.json').exists() else {'status':'not_run_failed_prior_fixture','passed':False,'actual_synthetic_task_exec_commands':0,'model_api_calls':0,'api_tokens':0})
    emit('approved_policy_gate_composition.json',json.loads((PUBLIC/'approved_policy_gate_composition.json').read_text()) if (PUBLIC/'approved_policy_gate_composition.json').exists() else {'status':'not_formed_failed_runtime_Gate0','policy_activated':False,'new_model_calls':0})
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
    from .render_report import render
    render(a,token,new,units,history,image,carry)
    print(json.dumps({'terminal_reports_written':True,'status':a['status'],'new_calls':new['calls'],'new_tokens':new['confirmed_tokens'],'charged_tokens':token['confirmed_plus_retained_reservations']}))
if __name__=='__main__':main()
