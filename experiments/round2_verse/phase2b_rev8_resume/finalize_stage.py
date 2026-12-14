"""Mac storage-only stage decisions from independently verified worker receipts."""
from pathlib import Path
import argparse
import hashlib
import json
import time
from .gate_policy import CRITERIA,SUBCAPS

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();run=a.run_dir
    assert run.resolve().parent==WORK.resolve()
    plan=json.loads((run/'plan.json').read_text());status=json.loads((run/'latest-status.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text());index=json.loads((run/'verified_archive_member_sha256.json').read_text());stage=plan['stage']
    assert status['terminal'] and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    meta=run/'verified_metadata'
    def read(name,default=None):
        p=meta/name
        if not p.exists():return default
        raw=p.read_bytes();assert index['output/'+name]=={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'type':'file'}
        return json.loads(raw)
    def emit(name,v):(PUBLIC/name).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
    ledger=read('ledger_export.json');assert ledger is not None and ledger['simulation_only'] is False
    events=ledger['events'];assert len(events)==status['model_api_calls'] and ledger['confirmed_tokens']==status['api_tokens']
    charge=lambda rows:sum(e['used'] if e['state'] in ('settled','bound_violation') else e['reserved'] for e in rows)
    sub=[e for e in events if e['stage']==stage]
    summary=read('stage_program_summary.private.json',{});worker=read('worker_summary.json',{});episodes=read('episode_telemetry.private.json',[]);rejections=read('rejections.json',None)
    if not episodes:
        episodes=read('episode_telemetry-swe.private.json',[])+read('episode_telemetry-imo.private.json',[])
    if stage=='2B-2':
        swe=read('s0_calibration_swe.private.json');imo=read('s0_calibration_imo.private.json')
        for domain,value in [('swe',swe),('imo',imo)]:
            observed=[r for r in episodes if r['domain']==('swe' if domain=='swe' else 'imo_grading')]
            agent_completed=sum(bool(r.get('completed')) and not r.get('error_type') for r in observed)
            completed=sum(r.get('grader_offline') is True for r in observed) if domain=='swe' else (value['n'] if value else 0)
            prompt=sum(r.get('prompt_tokens_reported',0) for r in observed);cached=sum(r.get('cached_tokens',0) for r in observed)
            missing=sum(r.get('cache_telemetry_missing_requests',0) for r in observed)
            emit('s0_calibration_'+domain+'.json',{'status':'completed' if value is not None else 'incomplete_failed_gate',
                 'planned_questions':10,'completed_questions':completed,'agent_completed_questions':agent_completed,'attempted_questions':len(observed),
                 'partial_observations':{'officially_graded_questions':sum(r.get('grader_offline') is True for r in observed) if domain=='swe' else (value.get('n') if value else 0),
                     'infrastructure_or_protocol_faults':sum(bool(r.get('error_type')) for r in observed),'model_calls':sum(r.get('calls',0) for r in observed),
                     'confirmed_tokens':sum(r.get('confirmed_tokens',0) for r in observed),'unknown_requests':sum(r.get('unknown_requests',0) for r in observed),
                     'prompt_tokens_reported':prompt,'cached_tokens_reported':cached,'cache_telemetry_missing_requests':missing,
                     'cache_hit_rate_if_complete':cached/prompt if prompt and missing==0 and not any(r.get('unknown_requests') for r in observed) else None,
                     'full_frozen10_score':value.get('pass_at_1',value.get('exact_label_accuracy')) if value else None},
                 'metrics':value,'worker_archive_sha256':proof['sha256'],'private_outputs_not_published':True})
        rows=[r for r in episodes if r['domain']=='swe']
        graders=bool(swe and imo and swe['n']==imo['n']==10 and len(rows)==10 and all(r.get('grader_offline') is True and r.get('grader_llm_calls')==0 for r in rows) and imo['offline_grader'] and imo['grader_llm_calls']==0)
        criteria={'both_offline_graders_normal':graders,'zero_firewall_violations':rejections==[],
            'no_systemic_runtime_or_codec_fault':len(episodes)==20 and all(r.get('completed') is True and not r.get('error_type') and r['unknown_requests']==0 for r in episodes),
            'SWE_real_failure_headroom':bool(swe and swe['n']==10 and 0<swe['pass_at_1']<1),
            'SWE_no_infrastructure_collapse':len(rows)==10 and all(r.get('completed') and not r.get('error_type') and r.get('grader_offline') for r in rows),
            'both_domains_nonzero_unsaturated_and_valid_labels':bool(swe and imo and 0<swe['pass_at_1']<1 and 0<imo['exact_label_accuracy']<1 and imo['valid_label_rate']==1),
            'budget_within_caps':charge(sub)<=SUBCAPS[stage] and charge(events)<=20000000 and not any(e['state']=='bound_violation' for e in events)}
        assert set(criteria)==CRITERIA[stage]
        passed=status['exit_code']==0 and summary.get('status')=='passed' and all(criteria.values())
    else:
        assert stage=='2B-3'
        criteria={'worker_full_micro_round_completed':status['exit_code']==0 and summary.get('status')=='passed',
             'one_candidate_one_outer_update':summary.get('round',{}).get('candidates')==1 and summary.get('round',{}).get('rounds')==1,
             'nonempty_static_legal_g1':bool(summary.get('round',{}).get('g_diff_bytes',0)>0 and not summary.get('round',{}).get('static_issues')),
             'double_domain_real_concurrent_S0_swap':len(summary.get('swaps',[]))==2 and all(s['same_fresh_s0_bytes_and_modes'] and s['concurrent_alive_proof']['both_roles_alive'] and s['concurrent_alive_proof']['different_namespaces'] and s['additional_model_calls']==0 for s in summary.get('swaps',[])),
             'zero_firewall_model_rejections':rejections==[],'budget_within_caps':charge(sub)<=SUBCAPS[stage] and charge(events)<=20000000}
        passed=status['exit_code']==0 and all(criteria.values())
        emit('smoke_round_summary.json',{'status':'awaiting_substantive_asset_review' if passed else 'failed','round':summary.get('round'),
             'reason':worker.get('error_message'),'criteria':criteria,'raw_g_diff_review_required':True,'one_attempt_only':True,'archive_sha256':proof['sha256']})
        emit('smoke_abc_dryrun.json',read('smoke_abc_dryrun.private.json',{'status':'not_generated','reason':'micro round stopped before a legal g1 manifest'}))
        emit('smoke_dual_rail_swap_check.json',{'status':'passed' if criteria['double_domain_real_concurrent_S0_swap'] else 'not_passed','swaps':summary.get('swaps',[]),'additional_model_calls':0})
        # Do not publish source-specific text without reviewing the actual diff.
        diff=meta/'smoke_g.diff'
        if not diff.exists():diff=meta/'real-job/smoke_g.diff'
        if diff.exists():
            raw=diff.read_bytes();assert index['output/'+str(diff.relative_to(meta))]['sha256']==hashlib.sha256(raw).hexdigest()
            (run/'smoke_g.private.diff').write_bytes(raw)
        if passed:
            emit('stage3_preliminary_verification.json',{'status':'needs_substantive_diff_and_privacy_review','criteria':criteria,'archive_sha256':proof['sha256']})
            print(json.dumps({'Gate2B3':'not_yet_final','reason':'real g1 substantive and privacy audit remains','confirmed_tokens':ledger['confirmed_tokens']}));return
    gate={'schema':'verse-phase2b-rev8-resume-gate/v1','substage':stage,'status':'passed' if passed else 'failed',
         'config_sha256':hashlib.sha256((run/'bundle/phase2b_rev8_resume/config.json').read_bytes()).hexdigest(),'criteria':criteria,
         'oss_cli_full_readback_verified':True,'worker_archive_sha256':proof['sha256'],'confirmed_phase2b_tokens':ledger['confirmed_tokens'],'charged_phase2b_tokens':charge(events)}
    target=WORK/'gates'/(stage+'.json');assert not target.exists();target.write_text(json.dumps(gate,indent=2)+'\n')
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());acceptance['substage_status'][stage]=gate['status'];acceptance['gate'+stage[-1]]=gate
    acceptance.update(cumulative_phase2b_real_model_calls=len(events),cumulative_phase2b_confirmed_tokens=ledger['confirmed_tokens'],
                      real_model_calls=len(events)-1235,api_tokens=ledger['confirmed_tokens']-5840709)
    if not passed:
        stop={'status':'failed','failed_gate':stage,'reason':worker.get('error_message','Mandatory workload criterion failed'),
              'failed_criteria':[k for k,v in criteria.items() if not v],'no_rerun_or_prompt_change':True,'created_unix':time.time()}
        (WORK/'STOP_LOSS.json').write_text(json.dumps(stop,indent=2)+'\n');acceptance.update(status='failed',stop_loss=stop,further_experiment_requires_new_explicit_human_review=True)
        if stage=='2B-2':acceptance['substage_status']['2B-3']='not_run_failed_prior_gate'
    emit('phase2b_acceptance.json',acceptance)
    print(json.dumps({'stage':stage,'gate':gate['status'],'cumulative_phase2b_tokens':ledger['confirmed_tokens'],'new_Rev8_tokens':ledger['confirmed_tokens']-5840709}))


if __name__=='__main__':main()
