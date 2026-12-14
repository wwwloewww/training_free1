"""Zero-key/zero-API Gate1 from accepted, byte-pinned full archive evidence."""
from pathlib import Path
import copy
import hashlib
import json
from .carry_policy import decide_full,hashes,RECOVERY_SHA,FULL_ARCHIVES
from .gate_policy import CRITERIA

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';HERE=Path(__file__).parent;PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def emit(name,value):(PUBLIC/name).write_text(json.dumps(value,indent=2)+'\n')
def main():
    assert not (WORK/'STOP_LOSS.json').exists()
    gate0=json.loads((WORK/'gates/2B-0.json').read_text());assert gate0['status']=='passed' and all(gate0['criteria'].values())
    assert json.loads((PUBLIC/'task_image_preflight.json').read_text())['status']=='passed'
    e=json.loads((HERE/'full_carry_evidence.json').read_text());receipts=[json.loads(line) for line in (WORK/'layered_history_cli_receipts.jsonl').read_text().splitlines()]
    cache=WORK/'carry-source';probe='0b67758374b4989d3a7ab391a0edf7e7ce7f615a73e4963054b5fa54e033a157';delivery='d7df4311fd144f319fb5393c8478de902916050812e12161f1b91a668fdb1152'
    assert e['aggregate']==json.loads((cache/probe/'output/provider_probes.private.json').read_text())
    raw=(cache/delivery/'light_results/artifact_status_recovery.json').read_bytes();assert hashlib.sha256(raw).hexdigest()==e['recovery_sha256']==RECOVERY_SHA
    assert e['recovery']==json.loads(raw)
    old=json.loads((cache/delivery/'light_results/phase2b_acceptance.json').read_text())['gate1']
    assert old['status']=='passed' and set(old['criteria'])==CRITERIA['2B-1'] and all(v is True for v in old['criteria'].values())
    decision=decide_full(hashes(HERE),receipts,e['aggregate'],e['recovery'],e['recovery_sha256'],e['approval'])
    assert decision['Gate2B1_entirely_carried'] and all(decision['checks'].values()),'Carry failed closed; model retest is forbidden'
    decision.update(status='passed',actual_phase1_carry_applied=True,Gate0_full_passed=True,Gate0_real_image_lifecycle_passed=True)
    decision.update(explicit_carry_archive_proofs=[{k:r[k] for k in ('sha256','bytes','members','oss_cli_full_readback_verified','all_member_sha256_verified')} for r in receipts if r['sha256'] in FULL_ARCHIVES],accepted_Rev7_recovery_sha256=RECOVERY_SHA,explicit_human_authorization_sha256=e['approval']['authorization_sha256'])
    emit('carry_over_decision.json',decision)
    gate={'schema':'verse-phase2b-rev8-resume-gate/v1','substage':'2B-1','status':'passed','config_sha256':hashlib.sha256((HERE/'config.json').read_bytes()).hexdigest(),
        'criteria':{k:True for k in CRITERIA['2B-1']},'solver_lock':decision['prior_solver_lock'],'oss_cli_full_readback_verified':True,
        'qualification_basis':'explicitly accepted Rev7 full coach + Rev6 E1 and optional diagnostics; four full archives and recovery SHA exact',
        'new_model_api_calls':0,'new_api_tokens':0,'historical_calls':1235,'historical_confirmed_tokens':5840709,'historical_charged_tokens':6140709,
        'historical_unknown_requests':1,'historical_unknown_reservations':300000,'qualifying_qwen_unknown_requests':0,'carry_over_decision':decision}
    path=WORK/'gates/2B-1.json';assert not path.exists();path.write_text(json.dumps(gate,indent=2)+'\n')
    source=ROOT/'results/round2_verse/phase2b_rev7'
    for name in ('provider_probes.json','request_bound_recommendations.json','native_flight_audit.json','argument_fidelity_diagnostic.json'):
        original=json.loads((source/name).read_text());value=copy.deepcopy(original)
        value.update(Rev8_result_carried=True,source_revision='Rev7',source_commit='eeab775c88f4d69906ea7058554dd1712c4886eb',new_Rev8_model_calls=0,new_Rev8_api_tokens=0,
            original_Rev7_platform_status='FAILED',original_recovery_explicitly_human_accepted=True,full_carry_decision='carry_over_decision.json')
        if name=='provider_probes.json':
            for model in value.get('models',[]):
                model['source_Rev7_row']=copy.deepcopy(model);model.update(result_carried=True,calls=0,confirmed_tokens=0,new_Rev8_calls=0)
            value['Rev8_qualification_status']='passed_entirely_carried'
        if name=='native_flight_audit.json':value.update(status='carried_verified_no_new_Rev8_probe_calls',observations_are_from='Rev7 synthetic coach probes; not new Rev8 benchmark requests')
        emit(name,value)
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text());acceptance['substage_status']['2B-1']='passed';acceptance.update(gate1=gate,solver_lock=gate['solver_lock'],real_model_calls=0,api_tokens=0,cumulative_phase2b_real_model_calls=1235,cumulative_phase2b_confirmed_tokens=5840709,cumulative_confirmed_plus_retained_reservations=6140709)
    emit('phase2b_acceptance.json',acceptance)
    print(json.dumps({'Gate2B1':'passed_entirely_carried','new_calls':0,'new_tokens':0,'historical_unknown_reservation_preserved':300000}))


if __name__=='__main__':main()
