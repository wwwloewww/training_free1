"""Resume metadata/history setup only. No model keys, data, images or experiments."""
from pathlib import Path
import copy
import hashlib
import json
import os
import subprocess
import time
from infra.oss import BUCKET,PREFIX

ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).parent
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def read(p):return json.loads(p.read_text())
def emit(p,v):p.write_text(json.dumps(v,indent=2)+'\n')
def main():
    assert not (WORK/'layered_history_plan.json').exists()
    prior=ROOT/'work/round2_verse/phase2b_rev8';plan=copy.deepcopy(read(prior/'layered_history_plan.json'))
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','ls','oss://'+BUCKET+'/'+PREFIX],env=env,capture_output=True,text=True,timeout=180);assert cp.returncode==0
    rows={}
    for line in cp.stdout.splitlines():
        bits=line.split()
        if len(bits)==8 and bits[-1].startswith('oss://'):rows[bits[-1]]=bits[:-1]
    assert len(rows)>=13226
    old=plan['baseline_metadata_rows'];assert all(rows.get(k)==v for k,v in old.items())
    canonical=lambda v:hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    plan.update(schema='verse-phase2b-rev8-resume-layered-history-plan/v1',baseline_commit='2a7260bc345b6767bff417b8e65f24f223eb0986',baseline_metadata_rows=rows,baseline_metadata_sha256=canonical(rows))
    for name in ('verse-phase2b-rev8-zero-architecture-20261214-v1','verse-phase2b-rev8-calibration-20261214-v1'):
        row=read(prior/name/'cli_verified_receipt.json');assert row['oss_cli_full_readback_verified'] and row['all_member_sha256_verified']
        plan['full_CLI_read_checks'].append({'key':row['object_key'],'sha256':row['sha256'],'bytes':row['bytes'],'members':row['members'],'layout':'output','kind':'Rev8_full_archive'})
    row=read(ROOT/'results/round2_verse/phase2b_rev8/delivery_archive.json')
    plan['full_CLI_read_checks'].append({'key':PREFIX+row['object_suffix'],'sha256':row['sha256'],'bytes':row['bytes'],'members':row['members'],'layout':'delivery','kind':'Rev8_full_archive'})
    row=read(ROOT/'results/round2_verse/clone_diagnostic/worker_archive.json')
    plan['full_CLI_read_checks'].append({'key':row['object_key'],'sha256':row['sha256'],'bytes':row['bytes'],'members':row['members'],'layout':'output','kind':'clone_diagnostic_full_archive'})
    row=read(ROOT/'results/round2_verse/clone_diagnostic/delivery_archive.json')
    plan['full_CLI_read_checks'].append({'key':PREFIX+row['object_suffix'],'sha256':row['sha256'],'bytes':row['bytes'],'members':row['members'],'layout':'delivery','kind':'clone_diagnostic_full_archive'})
    assert len(plan['full_CLI_read_checks'])==14 and len({r['key'] for r in plan['full_CLI_read_checks']})==14
    emit(WORK/'layered_history_plan.json',plan);(WORK/'historical_oss_before.txt').write_text(cp.stdout)
    emit(WORK/'historical_snapshot.json',{'objects':len(rows),'canonical_metadata_sha256':canonical(rows),'baseline_commit':plan['baseline_commit']})
    # These are status-bearing review metadata, not copied passes for the new run.
    for name in ('codec_contract_symmetry_audit.json','native_protocol_audit.json'):
        old=read(ROOT/'results/round2_verse/phase2b_rev8'/name)
        value={'status':'pending_new_zero_gate','prior_Rev8_report':old,'new_remote_validation':'not_started','five_core_SHA_frozen':True}
        emit(PUBLIC/name,value)
    decision=read(HERE/'carry_over_decision.json');decision.update(status='eligible_after_Gate0',actual_phase1_carry_applied=False,historical_calls=1235,historical_confirmed_tokens=5840709,historical_charged_tokens=6140709,historical_permanent_reserved_tokens=300000)
    emit(HERE/'carry_over_decision.json',decision);emit(PUBLIC/'carry_over_decision.json',decision)
    emit(PUBLIC/'phase2b_acceptance.json',{'status':'in_progress','substage_status':{'2B-0':'not_started','2B-1':'not_started','2B-2':'not_started','2B-3':'not_started'},'model_API_key_read':False,'real_model_calls':0,'api_tokens':0,'prior_calls':1235,'prior_confirmed_tokens':5840709,'permanent_reserved_tokens':300000,'scientific_caps_unchanged':True})
    emit(PUBLIC/'budget_preflight.json',{'status':'budget_risk_requires_review_before_new_full_clean_calibration','original_stage2_cap':5000000,'historical_stage2_tokens':3641470,'remaining_stage2_tokens':1358530,'global_cap':20000000,'historical_charged_tokens':6140709,'remaining_global_tokens':13859291,'new_Stage2_request_sent':False,'budget_will_not_be_reset_or_raised_without_explicit_authorization':True,'past_partial_results_will_not_be_spliced_into_a_claimed_fresh10plus10':True,'observed_prior_new_calibration_tokens':3635010,'observed_prior_officially_graded_SWE_questions':3,'full_future_cost_not_guaranteed_from_partial_observations':True})
    print(json.dumps({'initialized':True,'historical_OSS_rows':len(rows),'full_CLI_reads_required':14,'prior_calls_preserved':1235,'Stage2_remaining_tokens':1358530,'model_key_read':False}))

if __name__=='__main__':main()
