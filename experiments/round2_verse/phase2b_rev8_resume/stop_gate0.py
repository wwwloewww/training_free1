"""Failure-preserving Gate0 delivery from full CLI/member-verified evidence."""
from pathlib import Path
import hashlib
import json
import time
from .gate_policy import CRITERIA
ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'
def main():
    run=WORK/'verse-phase2b-rev8-resume-zero-architecture-20261214-v1';status=json.loads((run/'latest-status.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text());index=json.loads((run/'verified_archive_member_sha256.json').read_text())
    assert status['terminal'] and status['exit_code']!=0 and status['model_api_calls']==status['api_tokens']==0 and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    def read(name):
        path=run/'verified_metadata'/name
        if not path.exists():return None
        raw=path.read_bytes();assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)};return json.loads(raw)
    def emit(name,value):(PUBLIC/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
    legacy=read('unit_tests.json');units=read('unit_tests_2b.new.json');fixture=read('phase2b_rev8_resume_dual_rail_fixture.json');uid=read('UID_negative_isolation.json');pid=read('PID_isolation.json');integrity=read('s0_integrity_pre_call.json')
    criteria={k:False for k in CRITERIA['2B-0']};criteria['legacy_51_regression']=bool(legacy and legacy['passed'] and legacy['tests_run']==51);criteria['historical_integrity']=json.loads((PUBLIC/'historical_integrity.json').read_text())['status']=='passed'
    for key,value in [('imo_nine_contracts',units and units.get('imo_contracts_passed')==9),('codec_history_symmetry_and_strict_rejection',units and units.get('codec_contracts_passed')==7),('native_tools_stream_history_and_strict_rejection',units and units.get('native_contracts_passed')==20),('registered_executor_ladder_and_coach_SHA_policy',units and units.get('ladder_contracts_passed')==14),('UID_private_inputs_isolation',uid and uid.get('passed')),('PID_private_and_concurrent_isolation',pid and pid.get('passed')),('s0_integrity_pre_call',integrity and integrity.get('passed')),('dual_rail_fixture_cycle',fixture and fixture.get('passed'))]:criteria[key]=bool(value)
    image=read('task_image_preflight.json');emit('task_image_preflight.json',image or {'status':'not_run','model_api_calls':0,'api_tokens':0,'reason':'Gate0 stopped earlier'})
    criteria['Rev8_image_cache_status_lock_full_carry_contracts']=bool(units and units.get('rev8_contracts_passed')==13)
    criteria['real_zero_token_SWE_image_lifecycle']=bool(image and image.get('status')=='passed')
    config=ROOT/'experiments/round2_verse/phase2b_rev8_resume/config.json';gate={'schema':'verse-phase2b-rev8-resume-gate/v1','substage':'2B-0','status':'failed','config_sha256':hashlib.sha256(config.read_bytes()).hexdigest(),'criteria':criteria,'model_api_calls':0,'api_tokens':0,'oss_cli_full_readback_verified':True,'worker_archive_sha256':proof['sha256']}
    dest=WORK/'gates/2B-0.json';dest.parent.mkdir(exist_ok=True);assert not dest.exists();dest.write_text(json.dumps(gate,indent=2)+'\n')
    stop={'status':'failed','failed_gate':'2B-0','reason':status.get('error_message','Zero-token mandatory gate failed'),'failed_criteria':[k for k,v in criteria.items() if not v],'no_rerun_or_prompt_change':True,'model_calls':0,'created_unix':time.time()};(WORK/'STOP_LOSS.json').write_text(json.dumps(stop,indent=2)+'\n')
    emit('unit_tests_2b.json',{'passed':False,'legacy_51':legacy,'new_99':units,'formal_UID_negative_isolation':uid,'PID_isolation':pid,'s0_integrity_pre_call':integrity,'full_dual_rail_fixture':fixture,'archive_sha256':proof['sha256']})
    emit('phase2b_acceptance.json',{'schema':'verse-phase2b-rev8-resume-acceptance/v1','status':'failed','failed_gate':'2B-0','substage_status':{'2B-0':'failed','2B-1':'not_run_failed_prior_gate','2B-2':'not_run_failed_prior_gate','2B-3':'not_run_failed_prior_gate'},'gate0':gate,'stop_loss':stop,'model_API_key_read':False,'real_model_calls':0,'api_tokens':0})
    for name,value in [('PID_isolation.json',pid),('UID_negative_isolation.json',uid),('s0_integrity_pre_call.json',integrity)]:emit(name,value or {'status':'not_run','passed':False,'reason':'Gate0 stopped before this check'})
    audit=json.loads((PUBLIC/'native_protocol_audit.json').read_text());audit['remote_validation_status']='failed_Gate0';audit['Rev8_remote_validation']='failed_Gate0';emit('native_protocol_audit.json',audit)
    review=json.loads((PUBLIC/'codec_contract_symmetry_audit.json').read_text());review.update(Rev8_remote_validation='failed_Gate0',remote_test_status='failed',remote_native_tests_passed=units.get('native_contracts_passed',0) if units else 0,worker_archive_sha256=proof['sha256']);emit('codec_contract_symmetry_audit.json',review)
    print(json.dumps({'Gate2B0':'failed','model_key_read':False,'new_model_calls':0,'no_rerun':True}))
if __name__=='__main__':main()
