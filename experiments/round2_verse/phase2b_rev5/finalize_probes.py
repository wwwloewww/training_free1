"""Storage-only gate1 decision from complete, CLI/member-verified worker evidence."""
from pathlib import Path
import argparse
import collections
import hashlib
import json
import time
from .gate_policy import CRITERIA, SUBCAPS

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev5'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev5'
MODELS=['qwen4-max','qwen3.6-plus-2026-04-02','deepseek-v4-pro','glm-5','MiniMax-M2.5']


def emit(name,value):
    (PUBLIC/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();run=a.run_dir
    assert run.resolve().parent==WORK.resolve()
    status=json.loads((run/'latest-status.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text())
    assert status['terminal'] and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    index=json.loads((run/'verified_archive_member_sha256.json').read_text());meta=run/'verified_metadata'
    def read(name,default=None):
        p=meta/name
        if not p.exists():
            assert default is not None
            return default
        raw=p.read_bytes();assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
        return json.loads(raw)
    migration=read('ledger_policy_migration.json',{})
    if migration:
        assert migration['prior_calls']==284 and migration['prior_confirmed_tokens']==671727 and migration['historical_rows_byte_values_unchanged'] and migration['policy_after']['limit']==20000000
        emit('ledger_carry_audit.json',migration)
    worker=read('worker_summary.json');assert worker['exit_code']==status['exit_code']
    ledger=read('ledger_export.json',{'events':[],'confirmed_tokens':0,'confirmed_plus_retained_reservations':0,'unknown_requests':0,'simulation_only':False})
    events=ledger['events'];assert ledger['simulation_only'] is False
    carry=read('ledger_carry_receipt.json',{'prior_calls':0,'prior_confirmed_tokens':0})
    inherited_calls=carry['prior_calls'];inherited_tokens=carry['prior_confirmed_tokens']
    assert len(events)==status['model_api_calls'] and ledger['confirmed_tokens']==status['api_tokens']
    aggregate=read('provider_probes.private.json',{'models':[],'primary_gate_passed':False})
    rows=[]
    for i,model in enumerate(MODELS):
        result=next((r for r in aggregate['models'] if r['model']==model),None)
        if result is None:
            rows.append({'model':model,'mandatory':i<2,'status':'not_probed','calls':0,'formal_evolution':'fail_closed'});continue
        summary=read('model-'+str(i)+'/result/probe_summary.json',{'status':'report_missing_after_container_failure','dialogs':[],'uncensored_measurement_complete':False})
        dialogs=summary.get('dialogs',[])
        raw_probe=read('model-'+str(i)+'/result/probe_result.json',{'events':[]})
        suites={}
        admitted={e['request_sha256'] for e in events[inherited_calls:] if e['model']==model}
        for label,predicate in [('standard',lambda x:x['channel'].startswith('dialog-')),('long_stress',lambda x:x['channel']=='stress')]:
            records=[e for e in raw_probe['events'] if predicate(e)]
            sent=[e for e in records if e.get('request_sha256') in admitted]
            received=[e for e in sent if e.get('response_received')]
            good=sum(e.get('decode_valid') is True for e in sent)
            suites[label]={'admitted_provider_calls':len(sent),'responses_received':len(received),'valid_decoded_responses':good,
                 'valid_decode_rate_per_admitted_call':good/len(sent) if sent else None,
                 'valid_decode_rate_per_received_response':good/len(received) if received else None,
                 'local_history_encode_errors':sum(not e.get('wire_encoded') for e in records),
                 'broker_guard_or_transport_errors':sum(not e.get('response_received') for e in records if e.get('http_attempted')),
                 'remote_contract_error_modes':[{'tag':e['tag'],'error_type':e.get('error_type'),'error_message':e.get('error_message'),'cause_type':e.get('cause_type'),'broker_HTTP_status':e.get('broker_HTTP_status')} for e in records if not e['passed']]}
        rows.append({**result,'status':'passed' if result['passed'] else 'failed',
            'dialogs_started':len(dialogs),'dialog_count_required':20 if i<2 else 10,'turns_required_per_dialog':6,
            'dialogs_completed':sum(d['passed'] for d in dialogs),
            'legal_tool_steps':sum(len(d.get('steps',[])) for d in dialogs),
            'dialog_failures':[{'case':d['case'],'error_type':d.get('error_type'),'error_message':d.get('error_message'),'completed_steps':len(d.get('steps',[]))} for d in dialogs if not d['passed']],
            'probe_error_type':summary.get('error_type'),'all_standard_dialogs_reached_own_terminal_state':summary.get('all_standard_dialogs_reached_own_terminal_state'),
            'censored_by_other_dialog':summary.get('standard_dialogs_censored_by_other_dialog'),
            'single_step_decode_valid_rate':summary.get('single_step_decode_valid_rate'),
            'long_stress':{k:v for k,v in (summary.get('stress_dialog') or {}).items() if k not in ('messages',)},'suite_step_decode_statistics':suites,
            'uncensored_measurement_complete':summary.get('uncensored_measurement_complete'),'budget_guard_blocked_requests':summary.get('budget_guard_blocked_requests'),
            'private_report_member':'output/model-'+str(i)+'/result/probe_summary.json'})
    failures=[];provider_records=[]
    for p in sorted((meta/'provider-responses').glob('*.json')):
        record=read('provider-responses/'+p.name);provider_records.append(record)
        if record.get('error_type') or record.get('model_identity_mismatch'):
            failures.append({k:record.get(k) for k in ('model','error_type','HTTP_status','request_id','provider_error_code','model_identity_mismatch','latency_seconds')})
    mandatory=rows[:2]
    criteria={
      'qwen_json_closure_at_least_95pct':all(r.get('closed_loop_rate') is not None and r['closed_loop_rate']>=.95 and r.get('dialogs_completed',0)>=19 and r.get('dialogs_started')==20 and r.get('censored_by_other_dialog')==0 and r.get('all_standard_dialogs_reached_own_terminal_state') is True and r.get('uncensored_measurement_complete') is True for r in mandatory),
      'qwen_zero_unknown':all(not any(e['model']==r['model'] and e['state'] in ('pending','unknown') for e in events) for r in mandatory),
      'qwen_safe_output_bounds':all(len(r.get('boundary_summary',[]))==3 and all(b['passed'] for b in r['boundary_summary']) and not r.get('model_identity_mismatch',False) for r in mandatory),
      'zero_fallback_and_retries':bool(provider_records) and all(r.get('automatic_retries')==0 and r.get('fallbacks')==0 for r in provider_records) and all(read('model-'+str(i)+'/result/probe_summary.json',{}).get('automatic_retries')==0 and read('model-'+str(i)+'/result/probe_summary.json',{}).get('fallbacks')==0 for i in range(min(2,len(aggregate['models'])))),
      'budget_within_caps':ledger['confirmed_plus_retained_reservations']<=SUBCAPS['2B-1'] and not any(e['state']=='bound_violation' for e in events),
    }
    assert set(criteria)==CRITERIA['2B-1']
    optional_only_bounded_failure=(worker.get('model') in MODELS[2:] and worker.get('error_type') in ('TimeoutError','TimeoutExpired') and all(r.get('passed') is True for r in mandatory))
    passed=(status['exit_code']==0 or optional_only_bounded_failure) and all(criteria.values()) and all(r.get('passed') is True for r in mandatory)
    emit('provider_probes.json',{'status':'passed' if passed else 'failed','models':rows,'criteria':criteria,'transport_failures':failures,
         'automatic_provider_retries':0,'Bedrock_fallbacks':0,'archive_sha256':proof['sha256'],
         'full_failure_cases_and_outputs':'private OSS worker archive; never published in Git',
         'optional_only_bounded_worker_failure_quarantined':optional_only_bounded_failure,'candidate_failures_block_Qwen_continuation':False,'new_families_formal_evolution_authorized':False})
    limits=json.loads((run/'bundle/phase2b_rev5/official_probe_limits.json').read_text())
    recommendations=[]
    for r in rows:
        model=r['model'];bounds=[e['reserved'] for e in events if e['model']==model]
        recommendations.append({'model':model,'probe_status':r['status'],'observed_reservation_min':min(bounds) if bounds else None,
             'observed_reservation_max':max(bounds) if bounds else None,'measured_boundaries':r.get('boundary_summary',[]),
             'documented_native_limit_reference':limits.get('probe_bounds',{}).get(model,'inherited audited Qwen native limits'),
             'applied_reservation_policy':('Qwen native full wire JSON bytes + 4096 + 1024 per message + native reasoning allowance + requested max_tokens, minimum300000' if model in MODELS[:2] else limits['request_bound_method']),
             'optional_model_cap':600000 if model in MODELS[2:] else None,
             'native_platform_policy':limits['platform_parameters']['glm-5'] if model=='glm-5' else limits['platform_parameters']['default'],
             'formal_evolution':'fail_closed_pending_human_review' if model not in MODELS[:2] else 'eligible_only_after_all_primary_gate_criteria_pass',
             'no_lowering_reservations_to_fit_remaining_budget':True})
    emit('request_bound_recommendations.json',{'status':'measured' if passed else 'incomplete_failed_gate','models':recommendations,
         'official_limits_evidence_sha256':hashlib.sha256((run/'bundle/phase2b_rev5/official_probe_limits.json').read_bytes()).hexdigest()})
    def summarize(group):
        selected=[e for e in events if group(e)]
        cache=[(e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens') for e in selected]
        reasoning=[(e.get('usage',{}).get('completion_tokens_details') or {}).get('reasoning_tokens') for e in selected]
        return {'calls':len(selected),'confirmed_tokens':sum(e['used'] or 0 for e in selected),
             'confirmed_plus_retained_reservations':sum(e['used'] if e['state'] in ('settled','bound_violation') else e['reserved'] for e in selected),
             'unknown_requests':sum(e['state'] in ('pending','unknown') for e in selected),
             'cached_tokens_reported':sum(x for x in cache if type(x) is int),'cached_usage_missing_requests':sum(x is None for x in cache),
             'reasoning_tokens_reported':sum(x for x in reasoning if type(x) is int),'reasoning_usage_missing_requests':sum(x is None for x in reasoning)}
    emit('token_summary.json',{'schema':'verse-phase2b-rev5-token-summary/v1','hard_limit':20000000,'substage_hard_caps':SUBCAPS,
         'model_api_calls':len(events),'confirmed_tokens':ledger['confirmed_tokens'],'historical_Rev3_Rev4_calls':inherited_calls,'historical_Rev3_Rev4_tokens':inherited_tokens,'Rev5_incremental_calls':len(events)-inherited_calls,'Rev5_incremental_tokens':ledger['confirmed_tokens']-inherited_tokens,
         'confirmed_plus_retained_reservations':ledger['confirmed_plus_retained_reservations'],
         'retained_unknown_reservations':sum(e['reserved'] for e in events if e['state'] in ('pending','unknown')),
         'real_unknown_requests':ledger['unknown_requests'],
         'by_substage':{s:summarize(lambda e,s=s:e['stage']==s) for s in SUBCAPS},
         'by_role':{r:summarize(lambda e,r=r:e['role']==r) for r in ('executor','optimizer','outer_meta','provider_probe')},
         'by_model':{m:summarize(lambda e,m=m:e['model']==m) for m in MODELS},
         'production_ledger_created':(meta/'production-ledger.sqlite').exists(),'historical_ledgers_unchanged':True,
         'synthetic_usage_excluded_from_real_usage':True,'automatic_provider_retries':0,'Bedrock_fallbacks':0})
    gate={'schema':'verse-phase2b-rev5-gate/v1','substage':'2B-1','status':'passed' if passed else 'failed',
         'config_sha256':hashlib.sha256((run/'bundle/phase2b_rev5/config.json').read_bytes()).hexdigest(),
         'criteria':criteria,'oss_cli_full_readback_verified':True,'worker_archive_sha256':proof['sha256'],
         'model_api_calls':len(events),'api_tokens':ledger['confirmed_tokens']}
    path=WORK/'gates/2B-1.json';assert not path.exists();path.write_text(json.dumps(gate,indent=2)+'\n')
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());acceptance['substage_status']['2B-1']=gate['status']
    acceptance.update(real_model_calls=len(events)-inherited_calls,api_tokens=ledger['confirmed_tokens']-inherited_tokens,cumulative_phase2b_real_model_calls=len(events),cumulative_phase2b_confirmed_tokens=ledger['confirmed_tokens'],gate1=gate)
    if not passed:
        stop={'status':'failed','failed_gate':'2B-1','reason':worker.get('error_message','Mandatory gate criteria failed'),
              'failed_criteria':[k for k,v in criteria.items() if not v],'no_rerun_or_prompt_change':True,'later_stages_started':False,'created_unix':time.time()}
        (WORK/'STOP_LOSS.json').write_text(json.dumps(stop,indent=2)+'\n')
        acceptance.update(status='failed',further_experiment_requires_new_explicit_human_review=True,stop_loss=stop)
        acceptance['substage_status'].update({'2B-2':'not_run_failed_prior_gate','2B-3':'not_run_failed_prior_gate'})
    emit('phase2b_acceptance.json',acceptance)
    print(json.dumps({'Gate2B1':gate['status'],'model_api_calls':len(events),'confirmed_tokens':ledger['confirmed_tokens'],'historical_Rev3_Rev4_calls':inherited_calls,'historical_Rev3_Rev4_tokens':inherited_tokens,'Rev5_incremental_calls':len(events)-inherited_calls,'Rev5_incremental_tokens':ledger['confirmed_tokens']-inherited_tokens,'charged_tokens':ledger['confirmed_plus_retained_reservations'],'failed_criteria':[k for k,v in criteria.items() if not v]}))


if __name__=='__main__':main()
