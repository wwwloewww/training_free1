"""Finalize one observed micro round after complete source/privacy inspection.

The review file records the assistant's actual inspection; it is not human ABC
approval and cannot authorize further experiments. No model calls occur here.
"""
from pathlib import Path
import argparse
import hashlib
import json
import time
from .budget_projection import main as project

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'
def emit(name,value):(PUBLIC/name).write_text(json.dumps(value,indent=2)+'\n')
def main():
    p=argparse.ArgumentParser();p.add_argument('--run-dir',type=Path,required=True);p.add_argument('--review',type=Path,required=True);a=p.parse_args();run=a.run_dir
    assert run.resolve().parent==WORK.resolve() and a.review.resolve().is_relative_to(WORK.resolve())
    proof=json.loads((run/'cli_verified_receipt.json').read_text());assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    review=json.loads(a.review.read_text());assert review['review_kind']=='assistant_complete_source_and_privacy_review' and review['worker_archive_sha256']==proof['sha256']
    private=run/'smoke_g.private.diff';raw=private.read_bytes();assert review['complete_g_diff_sha256']==hashlib.sha256(raw).hexdigest()
    index=json.loads((run/'verified_archive_member_sha256.json').read_text());member=next(k for k in ('output/smoke_g.diff','output/real-job/smoke_g.diff') if k in index and index[k]['sha256']==review['complete_g_diff_sha256']);assert index[member]['bytes']==len(raw)
    privacy=review['no_benchmark_text_answers_credentials_or_private_validation_information'] is True
    if privacy:(PUBLIC/'smoke_g.diff').write_bytes(raw)
    else:(PUBLIC/'smoke_g.diff').write_text('# Complete private diff withheld from public Git after privacy review.\n# Archive '+proof['sha256']+'; member '+member+'; SHA256 '+hashlib.sha256(raw).hexdigest()+'\n')
    emit('smoke_g_source_review.json',{**review,'actual_diff_bytes':len(raw),'actual_diff_archive_member':member,'empty_diff_is_unexecuted_delivery_placeholder':False,'full_diff_preserved_in_verified_private_OSS':True,'raw_diff_published':privacy,'semantic_ABC_human_approval':False,'new_model_calls':0})
    smoke=json.loads((PUBLIC/'smoke_round_summary.json').read_text());criteria=dict(smoke['criteria']);criteria.update(real_optimizer_asset_substantive=bool(raw) and review['explicit_meta_asset_substantive_beyond_formatting_or_comments'] is True,complete_privacy_review=privacy,protocol_and_train_validation_redlines_preserved=review['no_native_tool_repair_unescape_LF_reasoning_or_validation_targeting'] is True,complete_candidate_hook_source_review=review['all_candidate_and_meta_executable_hooks_reviewed'] is True)
    data=(run/'verified_metadata/ledger_export.json').read_bytes()
    assert index['output/ledger_export.json']=={'type':'file','bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    events=json.loads(data)['events'];assert len(events)>=1021 and sum(e['used'] or 0 for e in events[:1021])==2205699
    assert sum(e['reserved'] for e in events[:1021] if e['state'] in ('pending','unknown'))==300000
    criteria['zero_new_unknown_or_bound_violations']=not any(e['state'] in ('pending','unknown','bound_violation') for e in events[1021:])
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());passed=all(criteria.values())
    candidate={**acceptance,'status':'passed' if passed else 'failed','substage_status':{**acceptance['substage_status'],'2B-3':'passed' if passed else 'failed'}}
    project(candidate)
    projection=json.loads((PUBLIC/'phase2c_budget_projection.json').read_text());criteria['actual_observed_cost_projection_written']='2B-3' in projection['measured_costs'] and (not passed or projection['conditional_micro_projections'] is not None)
    passed=all(criteria.values());target=WORK/'gates/2B-3.json'
    if not target.exists():
        gate={'schema':'verse-phase2b-rev8-resume-gate/v1','substage':'2B-3','status':'passed' if passed else 'failed','config_sha256':hashlib.sha256((run/'bundle/phase2b_rev8_resume/config.json').read_bytes()).hexdigest(),'criteria':criteria,'worker_archive_sha256':proof['sha256'],'oss_cli_full_readback_verified':True,'semantic_ABC_human_approval':False}
        target.write_text(json.dumps(gate,indent=2)+'\n');acceptance['gate3']=gate
    else:
        existing=json.loads(target.read_text());assert existing['status']=='failed' and not passed,'Never overwrite a failed scientific gate'
    acceptance['substage_status']['2B-3']='passed' if passed else 'failed';acceptance['status']='passed' if passed else 'failed'
    if not passed:
        stop={'status':'failed','failed_gate':'2B-3','reason':'Single observed micro update failed structural, substantive or privacy review; no repair or rerun','failed_criteria':[k for k,v in criteria.items() if not v],'no_rerun_or_prompt_change':True,'created_unix':time.time()}
        if not (WORK/'STOP_LOSS.json').exists():(WORK/'STOP_LOSS.json').write_text(json.dumps(stop,indent=2)+'\n')
        acceptance.setdefault('stop_loss',stop)
    acceptance.update(further_experiment_requires_new_explicit_human_review=True,stop_after_main_push=True);emit('phase2b_acceptance.json',acceptance)
    smoke.update(status='passed' if passed else 'failed',criteria=criteria,raw_g_diff_review_required=False,complete_g_diff_sha256=hashlib.sha256(raw).hexdigest(),actual_diff_bytes=len(raw),empty_diff_is_unexecuted_delivery_placeholder=False,semantic_ABC_human_approval=False);emit('smoke_round_summary.json',smoke)
    print(json.dumps({'Gate2B3':smoke['status'],'actual_g_diff_bytes':len(raw),'new_model_calls':0,'semantic_ABC_human_approval':False}))
if __name__=='__main__':main()
