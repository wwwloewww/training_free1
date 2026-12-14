"""Explicit Rev7 five-file evidence gate; coach is never carried."""
from pathlib import Path
import hashlib
from .model_policy import executor_pass

FIVE={'codec.py':'2b07b6050e298b0e901306b0f3330937dfb21391d67c99b609c30528af509129','codec_core.py':'79f6fec3dd4c28d0d6f751553d8082c4a811cec9515ed9362ca2ebe498fc14c6','native_streaming.py':'86b3073c0e96410fbd8157e8bc58262e9dd77a45fff53f645868653dcb831e49','broker.py':'d79db281dac209cd66282eee7ca3d5802c978baf3295c6f09cbde4d9124e8991','budget.py':'ebbbd14d4ac5a2d7eee099929aa11f785c20cfec6e2355ce71fea95ab9cbf495'}
ARCHIVES={'064228bff7acfa55bb34ead6ac5b78c0c8a986ec437582d1efa512eace619841','3abb3a146590338b90b2bbb4441587b2ce590781b90811d52c4bba8909042a4b'}
def hashes(root):return {n:hashlib.sha256((Path(root)/n).read_bytes()).hexdigest() for n in FIVE}
def decide(current,receipts,aggregate):
    verified={r['sha256'] for r in receipts if r.get('oss_cli_full_readback_verified') is True and r.get('all_member_sha256_verified') is True}
    same=current==FIVE;archives=ARCHIVES<=verified
    lock=aggregate.get('solver_lock');good=bool(lock and lock.get('candidate')=='E1' and lock.get('model')=='qwen3.7-plus-2026-05-26' and executor_pass(lock.get('gate_facts',{})))
    optionals=[r for r in aggregate.get('models',[]) if r.get('candidate','').startswith('optional:')]
    optional_good=len(optionals)==3 and {r.get('model') for r in optionals}=={'deepseek-v4-pro','glm-5','MiniMax-M2.5'} and all(r.get('unknown_requests')==0 and len(r.get('boundary_summary',[]))==3 and all(b.get('passed') is True for b in r['boundary_summary']) and r.get('formal_evolution')=='fail_closed_pending_human_review' for r in optionals)
    carry=bool(same and archives and good and optional_good)
    return {'schema':'verse-phase2b-rev8-resume-carry/v1','baseline_commit':'eeab775c88f4d69906ea7058554dd1712c4886eb','expected_five_core_sha256':FIVE,'current_five_core_sha256':current,'five_core_SHA_exact':same,'Rev6_archives_full_CLI_and_members_verified':archives,'E1_result_carried':carry,'E1_full_probe_required':not carry,'prior_solver_lock':lock if carry else None,'optional_diagnostics_carried':carry,'optional_formal_evolution':'fail_closed_pending_human_review','coach_result_carried':False,'coach_full_probe_required':True}
def qualification_zero_unknown(coach,solver):return coach.get('unknown_requests')==0 and solver.get('unknown_requests')==0

FULL_ARCHIVES=ARCHIVES|{'0b67758374b4989d3a7ab391a0edf7e7ce7f615a73e4963054b5fa54e033a157','d7df4311fd144f319fb5393c8478de902916050812e12161f1b91a668fdb1152'}
RECOVERY_SHA='df88b2b6662cccf9f5281283bde8bca3f6c3c3d744cc23b19a35b9e7a335fd80'
AUTHORIZATION_SHA='daf375407c94082b7954c9325433f334aee48f472f8193daa7d166ae53a5255e'

def decide_full(current,receipts,aggregate,recovery,recovery_sha,approval):
    """Rev8 has no fallback to fresh probes: any failed condition stops closed."""
    legacy=decide(current,receipts,aggregate)
    verified={r['sha256'] for r in receipts if r.get('oss_cli_full_readback_verified') is True and r.get('all_member_sha256_verified') is True}
    coach=next((r for r in aggregate.get('models',[]) if r.get('model')=='qwen4-max'),{})
    coach_ok=all(coach.get(k) is True for k in ('passed','long_stress_passed','all_standard_dialogs_reached_own_terminal_state','uncensored_measurement_complete')) and coach.get('dialogs_completed',0)>=19 and coach.get('attempted_dialogs')==20 and coach.get('closed_loop_rate',0)>=.95 and coach.get('censored_by_other_dialog')==0 and coach.get('unknown_requests')==coach.get('automatic_retries')==coach.get('fallbacks')==0 and coach.get('model_identity_mismatch') is False and coach.get('response_model_id')=='qwen4-max' and len(coach.get('boundary_summary',[]))==3 and all(b.get('passed') is True for b in coach['boundary_summary'])
    recovery_ok=recovery_sha==RECOVERY_SHA and recovery.get('official_platform_status')=='FAILED' and recovery.get('worker_scientific_exit_code')==0 and recovery.get('artifact',{}).get('sha256')=='0b67758374b4989d3a7ab391a0edf7e7ce7f615a73e4963054b5fa54e033a157' and all(recovery.get(k) is True for k in ('primary_gate_reported_by_original_worker','full_OSS_CLI_readback_verified','all_member_SHA_verified','entire_executed_source_snapshot_matches_submitted_manifest','historical_885_rows_and_300K_reservation_preserved')) and recovery.get('model_requests_replayed')==0 and recovery.get('model_responses_or_scores_or_ledger_rows_modified') is False and recovery.get('original_OSS_status_object_replaced') is False
    human_ok=approval.get('authorization_sha256')==AUTHORIZATION_SHA and approval.get('Rev7_postarchive_recovery_explicitly_accepted') is True and approval.get('approved_recovery_sha256')==RECOVERY_SHA
    checks={'five_core_exact':current==FIVE,'all_four_carry_archives_verified':FULL_ARCHIVES<=verified,'E1_and_optional_valid':legacy['E1_result_carried'] and legacy['optional_diagnostics_carried'],'Rev7_coach_complete_zero_unknown':coach_ok,'Rev7_original_recovery_intact':recovery_ok,'explicit_human_recovery_acceptance':human_ok}
    passed=all(checks.values())
    return {'schema':'verse-phase2b-rev8-resume-carry/v1','baseline_commit':'eeab775c88f4d69906ea7058554dd1712c4886eb','status':'eligible_after_Gate0' if passed else 'failed_closed','checks':checks,
        'expected_five_core_sha256':FIVE,'current_five_core_sha256':current,'E1_result_carried':passed,'coach_result_carried':passed,'optional_diagnostics_carried':passed,
        'prior_solver_lock':aggregate.get('solver_lock') if passed else None,'Gate2B1_entirely_carried':passed,'new_model_calls':0,'new_api_tokens':0,
        'coach_full_probe_required':False,'E1_full_probe_required':False,'on_failure':'fail_closed; no silent skip or model retest',
        'optional_formal_evolution':'fail_closed_pending_human_review','Rev7_original_platform_status':'FAILED','Rev7_recovery_human_accepted':human_ok and recovery_ok,
        'historical_calls':1235,'historical_confirmed_tokens':5840709,'historical_unknown_requests':1,'historical_permanent_reserved_tokens':300000,'historical_charged_tokens':6140709}
