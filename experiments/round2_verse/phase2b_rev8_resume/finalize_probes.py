"""Storage-only replay of the registered ladder from CLI/member-verified facts."""
from pathlib import Path
import argparse,hashlib,json,time
from .gate_policy import CRITERIA,SUBCAPS
from .model_policy import OPTIONALS,executor_pass
from .carry_policy import decide,hashes,qualification_zero_unknown
ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def emit(name,data):(PUBLIC/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')

def stats(rows):
    prompt=sum(e.get('usage',{}).get('prompt_tokens',0) for e in rows);cached=[(e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens') for e in rows]
    reasoning=[(e.get('usage',{}).get('completion_tokens_details') or {}).get('reasoning_tokens') for e in rows]
    return {'calls':len(rows),'confirmed_tokens':sum(e['used'] or 0 for e in rows),'confirmed_plus_retained_reservations':sum(e['used'] if e['state'] in ('settled','bound_violation') else e['reserved'] for e in rows),'unknown_requests':sum(e['state'] in ('pending','unknown') for e in rows),'prompt_tokens_reported':prompt,'cached_tokens_reported':sum(x for x in cached if type(x) is int),'cache_telemetry_missing_requests':sum(x is None for x in cached),'input_cache_hit_rate_if_complete':sum(cached)/prompt if prompt and all(type(x) is int for x in cached) else None,'reasoning_tokens_reported':sum(x for x in reasoning if type(x) is int),'reasoning_telemetry_missing_requests':sum(x is None for x in reasoning)}

def main():
    raise PermissionError("Rev8 uses accepted full Gate1 carry only; use finalize_carry, never mutate or recreate old probe evidence")
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);run=ap.parse_args().run_dir;assert run.resolve().parent==WORK.resolve()
    status=json.loads((run/'latest-status.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text());index=json.loads((run/'verified_archive_member_sha256.json').read_text());meta=run/'verified_metadata'
    assert status['terminal'] and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    def read(name,default=None):
        p=meta/name
        if not p.exists():return default
        raw=p.read_bytes();assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};return json.loads(raw)
    worker=read('worker_summary.json',{});ledger=read('ledger_export.json',{'events':[],'confirmed_tokens':0,'confirmed_plus_retained_reservations':0,'unknown_requests':0,'simulation_only':False});assert not ledger['simulation_only']
    events=ledger['events'];assert len(events)==status['model_api_calls'] and ledger['confirmed_tokens']==status['api_tokens']
    carry=read('ledger_carry_receipt.json',{});unchanged=read('historical_ledger_rows_unchanged.json',{})
    if carry:
        assert carry['prior_calls']==885 and carry['prior_confirmed_tokens']==1974025 and unchanged.get('historical_rows_unchanged') is True and unchanged['historical_rows_sha256']==carry['historical_event_rows_sha256']
        emit('ledger_carry_audit.json',{**carry,'post_run_historical_rows_unchanged':True})
    aggregate=read('provider_probes.private.json',{'models':[],'resolved_candidates':{'E1':None,'E2':None},'solver_lock':None,'optional_diagnostics_completed':[],'primary_gate_passed':False})
    original=aggregate['models'];rows=[];raw_records=[]
    for path in sorted((meta/'provider-responses').glob('*.json')):raw_records.append(read('provider-responses/'+path.name))
    new_events=events[885:] if carry else []
    for result in original:
        row=dict(result);folder=result.get('folder')
        if folder:
            summary=read(folder+'/result/probe_summary.json',{});trace=read(folder+'/result/probe_result.json',{'events':[]});dialogs=summary.get('dialogs',[])
            assert row['dialogs_completed']==sum(d['passed'] for d in dialogs)
            assert row['closed_loop_rate']==summary.get('closed_loop_rate') and row['boundary_summary']==summary.get('boundaries',[]) and row['long_stress_passed']==((summary.get('stress_dialog') or {}).get('passed'))
            assert row['attempted_dialogs']==summary.get('attempted_dialogs') and row['uncensored_measurement_complete']==summary.get('uncensored_measurement_complete')
            own=[e for e in new_events if e['model']==row['model']];assert len(own)==row['calls'] and sum(e['state'] in ('pending','unknown') for e in own)==row['unknown_requests']
            native=[r for r in raw_records if r['model']==row['model']];assert any(r.get('model_identity_mismatch') for r in native)==row['model_identity_mismatch']
            known_identities={r['response']['model'] for r in native if r.get('response') and not r.get('model_identity_mismatch')}
            if row.get('response_model_id'):assert known_identities=={row['response_model_id']}
            admitted={e['request_sha256'] for e in own};suites={}
            for label,pred in [('standard',lambda x:x['channel'].startswith('dialog-')),('long_stress',lambda x:x['channel']=='stress')]:
                selected=[x for x in trace['events'] if pred(x)];sent=[x for x in selected if x.get('request_sha256') in admitted];received=[x for x in sent if x.get('response_received')];good=sum(x.get('decode_valid') is True for x in sent)
                suites[label]={'admitted_provider_calls':len(sent),'responses_received':len(received),'valid_decoded_responses':good,'valid_decode_rate_per_admitted_call':good/len(sent) if sent else None,'valid_decode_rate_per_received_response':good/len(received) if received else None,'local_history_encode_errors':sum(not x.get('wire_encoded') for x in selected),'broker_guard_or_transport_errors':sum(x.get('http_attempted') and not x.get('response_received') for x in selected),'remote_contract_error_modes':[{k:x.get(k) for k in ('tag','error_type','error_message','cause_type','broker_HTTP_status')} for x in selected if not x['passed']]}
            row.update(dialogs_started=len(dialogs),dialog_count_required=20 if row['mandatory'] else 10,turns_required_per_dialog=6,
                dialog_failures=[{'case':d['case'],'error_type':d.get('error_type'),'error_message':d.get('error_message'),'completed_steps':len(d.get('steps',[]))} for d in dialogs if not d['passed']],
                long_stress={k:v for k,v in (summary.get('stress_dialog') or {}).items() if k!='messages'},suite_step_decode_statistics=suites,
                private_report_member='output/'+folder+'/result/probe_summary.json')
        rows.append(row)
    carried=json.loads((run/'bundle/phase2b_rev8_resume/carried_probe_evidence.json').read_text())
    decision=decide(hashes(run/'bundle/phase2b_rev8_resume'),carried['archive_receipts'],carried['aggregate'])
    verified_carry=read('carry_over_receipt.json',{})
    if aggregate.get('models'):
        assert verified_carry.get('E1_result_carried')==decision['E1_result_carried'] and verified_carry.get('optional_diagnostics_carried')==decision['optional_diagnostics_carried']
    lock=aggregate.get('solver_lock')
    if decision['E1_result_carried'] and lock is not None:assert lock==carried['aggregate']['solver_lock']
    for row in rows:
        if not row.get('result_carried'):continue
        source=next(r for r in carried['aggregate']['models'] if r['candidate']==row['candidate'])
        assert row['calls']==row['confirmed_tokens']==0 and row['source_calls']==source['calls'] and row['source_confirmed_tokens']==source['confirmed_tokens']
        for key in ('model','passed','dialogs_completed','closed_loop_rate','long_stress_passed','unknown_requests','boundary_summary','response_model_id'):assert row.get(key)==source.get(key)
        assert not any(e['model']==row['model'] for e in new_events)
    coach=next((r for r in rows if r['candidate']=='coach'),{});solver=next((r for r in rows if r['candidate']=='E1'),{})
    coach_summary=read((coach.get('folder') or 'model-0')+'/result/probe_summary.json',{})
    coach_plan=read((coach.get('folder') or 'model-0')+'/probe_plan.json',{})
    dispatch=read('client_dispatches.json',[]);cooldown=coach_summary.get('pre_stress_cooldown') or {}
    pacing=bool(coach_plan.get('dialog_concurrency')==2 and coach_plan.get('stress_cooldown_seconds')==30.0 and cooldown.get('elapsed_seconds',0)>=30 and len(dispatch)==len(new_events) and all(d['model']=='qwen4-max' and d['configured_minimum_seconds']==2.0 and (d.get('previous_dispatch_gap_seconds') is None or d['previous_dispatch_gap_seconds']>=2.0) for d in dispatch))
    active=[coach,solver];completed=set(aggregate.get('optional_diagnostics_completed',[]));diagnostics_complete=completed==set(OPTIONALS) and all(any(r.get('candidate')=='optional:'+name for r in rows) for name in OPTIONALS)
    criteria={
      'qwen_json_closure_at_least_95pct':all(r.get('passed') is True and r.get('dialogs_completed',0)>=19 and r.get('closed_loop_rate',0)>=.95 and r.get('long_stress_passed') is True for r in active),
      'qwen_zero_unknown':qualification_zero_unknown(coach,solver),
      'qwen_safe_output_bounds':all(len(r.get('boundary_summary',[]))==3 and all(b['passed'] for b in r['boundary_summary']) and not r.get('model_identity_mismatch') for r in active),
      'zero_fallback_and_retries':all(r.get('automatic_retries')==r.get('fallbacks')==0 for r in raw_records) and len(raw_records)==len(new_events),
      'budget_within_caps':ledger['confirmed_plus_retained_reservations']<=SUBCAPS['2B-1'] and ledger['confirmed_plus_retained_reservations']<=20000000 and not any(e['state']=='bound_violation' for e in events),
      'registered_executor_locked':lock is not None and bool(solver) and executor_pass(lock['gate_facts']),
      'bounded_cross_family_diagnostics_completed':diagnostics_complete,
      'five_frozen_core_and_verified_carry':decision['E1_result_carried'] and decision['optional_diagnostics_carried'],
      'coach_proactive_pacing_verified':pacing,
    };assert set(criteria)==CRITERIA['2B-1']
    passed=status['exit_code']==0 and bool(aggregate.get('primary_gate_passed')) and all(criteria.values())
    for row in rows:row['required_for_final_gate']=row.get('candidate')=='coach' or bool(lock and row.get('candidate')==lock['candidate'])
    emit('provider_probes.json',{'status':'passed' if passed else 'failed','models':rows,'criteria':criteria,'solver_lock':lock,'registered_order':['E1','E2'],'catalog_snapshot_sha256':aggregate.get('catalog_snapshot_sha256'),'resolved_candidates':aggregate.get('resolved_candidates'),'carry_over_decision':decision,'coach_carry_decision':aggregate.get('coach_carry_decision'),'historical_unknown_requests':1,'historical_unknown_reservations':300000,'revision_unknown_requests':ledger.get('revision_unknown_requests'),'qualifying_Qwen_unknown_requests':sum(r.get('unknown_requests',1) for r in active),'coach_pacing':{'verified':pacing,'dispatches':len(dispatch),'cooldown':cooldown,'dialog_concurrency':coach_plan.get('dialog_concurrency')},'optional_diagnostics_completed':list(completed),'automatic_provider_retries':0,'Bedrock_fallbacks':0,'archive_sha256':proof['sha256'],'candidate_failures_block_Qwen_continuation':False,'new_families_formal_evolution_authorized':False,'transport_failures':[{k:r.get(k) for k in ('model','error_type','HTTP_status','request_id','provider_error_code','stream_transport','model_identity_mismatch','latency_seconds')} for r in raw_records if r.get('error_type') or r.get('model_identity_mismatch')]})
    limits=json.loads((run/'bundle/phase2b_rev8_resume/official_probe_limits.json').read_text());recommendations=[]
    for row in rows:
        model=row.get('model');own=[e for e in new_events if model and e['model']==model]
        recommendations.append({'result_carried':row.get('result_carried',False),'source_recommendation':next((r for r in carried['request_bound_recommendations']['models'] if r['candidate']==row['candidate']),None) if row.get('result_carried') else None,'model':model or row.get('declared_target'),'candidate':row['candidate'],'probe_status':row['status'],'observed_reservation_min':min((e['reserved'] for e in own),default=None),'observed_reservation_max':max((e['reserved'] for e in own),default=None),'measured_boundaries':row.get('boundary_summary',[]),'primary_native_limit_evidence':limits.get('registered_executor_limits') if row['candidate'] in ('E1','E2') else None,'optional_model_cap':600000 if row['candidate'].startswith('optional:') else None,'formal_evolution':'fail_closed_pending_human_review' if row['candidate'].startswith('optional:') else 'eligible_only_if_final_primary_gate_passed','source_snapshot_required':True})
    emit('request_bound_recommendations.json',{'status':'measured' if passed else 'measured_failed_primary_gate','models':recommendations,'official_limits_evidence_sha256':hashlib.sha256((run/'bundle/phase2b_rev8_resume/official_probe_limits.json').read_bytes()).hexdigest(),'no_reservation_lowered_to_fit_remaining_budget':True})
    all_models=sorted({e['model'] for e in events})
    emit('token_summary.json',{'schema':'verse-phase2b-rev8-resume-token-summary/v1','hard_limit':20000000,'substage_hard_caps':SUBCAPS,'historical_Rev3_Rev4_Rev5_Rev6_calls':885,'historical_Rev3_Rev4_Rev5_Rev6_tokens':1974025,'Rev7_incremental_calls':len(new_events),'Rev7_incremental_tokens':sum(e['used'] or 0 for e in new_events),'model_api_calls':len(events),'confirmed_tokens':ledger['confirmed_tokens'],'confirmed_plus_retained_reservations':ledger['confirmed_plus_retained_reservations'],'real_unknown_requests':ledger['unknown_requests'],'historical_unknown_requests':1,'historical_retained_unknown_reservations':300000,'Rev7_new_unknown_requests':sum(e['state'] in ('pending','unknown') for e in new_events),'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),'by_substage':{stage:stats([e for e in events if e['stage']==stage]) for stage in SUBCAPS},'by_model':{m:stats([e for e in events if e['model']==m]) for m in all_models},'by_model_Rev7_only':{m:stats([e for e in new_events if e['model']==m]) for m in all_models},'by_role':{role:stats([e for e in events if e['role']==role]) for role in ('executor','optimizer','outer_meta','provider_probe')},'budget_reset':False,'historical_ledgers_unchanged':True,'automatic_provider_retries':0,'Bedrock_fallbacks':0})
    gate={'schema':'verse-phase2b-rev8-resume-gate/v1','substage':'2B-1','status':'passed' if passed else 'failed','config_sha256':hashlib.sha256((run/'bundle/phase2b_rev8_resume/config.json').read_bytes()).hexdigest(),'criteria':criteria,'solver_lock':lock,'oss_cli_full_readback_verified':True,'worker_archive_sha256':proof['sha256'],'model_api_calls':len(events),'api_tokens':ledger['confirmed_tokens'],'historical_unknown_requests':1,'historical_unknown_reservations':300000,'qualifying_qwen_unknown_requests':sum(r.get('unknown_requests',1) for r in active),'carry_over_decision':decision};path=WORK/'gates/2B-1.json';assert not path.exists();path.write_text(json.dumps(gate,indent=2)+'\n')
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());acceptance['substage_status']['2B-1']=gate['status'];acceptance.update(gate1=gate,solver_lock=lock,real_model_calls=len(new_events),api_tokens=sum(e['used'] or 0 for e in new_events),cumulative_phase2b_real_model_calls=len(events),cumulative_phase2b_confirmed_tokens=ledger['confirmed_tokens'])
    if not passed:
        stop={'status':'failed','failed_gate':'2B-1','reason':worker.get('error_message','Registered executor/coach mandatory criteria failed'),'failed_criteria':[k for k,v in criteria.items() if not v],'bounded_optional_diagnostics_completed':diagnostics_complete,'no_rerun_or_prompt_change':True,'later_stages_started':False,'created_unix':time.time()};(WORK/'STOP_LOSS.json').write_text(json.dumps(stop,indent=2)+'\n');acceptance.update(status='failed',stop_loss=stop,further_experiment_requires_new_explicit_human_review=True);acceptance['substage_status'].update({'2B-2':'not_run_failed_prior_gate','2B-3':'not_run_failed_prior_gate'})
    emit('phase2b_acceptance.json',acceptance);print(json.dumps({'Gate2B1':gate['status'],'locked_executor':lock['model'] if lock else None,'cumulative_tokens':ledger['confirmed_tokens'],'new_tokens':sum(e['used'] or 0 for e in new_events),'optional_diagnostics_completed':len(completed),'failed_criteria':[k for k,v in criteria.items() if not v]}))
if __name__=='__main__':main()
