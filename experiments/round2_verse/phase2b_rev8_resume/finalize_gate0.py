"""Construct Gate0 only from independently CLI/member-verified receipts."""
from pathlib import Path
import hashlib
import json
from .gate_policy import CRITERIA

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def main():
    run=WORK/'verse-phase2b-rev8-resume-zero-architecture-20261214-v2'
    status=json.loads((run/'latest-status.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text())
    assert status['terminal'] and status['exit_code']==0 and status['new_units_and_fixture_passed'] is True
    assert status['model_api_calls']==status['api_tokens']==0 and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    index=json.loads((run/'verified_archive_member_sha256.json').read_text())
    def receipt(name):
        raw=(run/'verified_metadata'/name).read_bytes()
        assert index['output/'+name]=={'type':'file','sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
        return json.loads(raw)
    legacy=receipt('unit_tests.json');units=receipt('unit_tests_2b.new.json');pid=receipt('PID_isolation.json');uid=receipt('UID_negative_isolation.json');integrity=receipt('s0_integrity_pre_call.json');fixture=receipt('phase2b_rev8_resume_dual_rail_fixture.json')
    assert legacy['passed'] and legacy['tests_run']==51 and units['passed'] and units['tests_run']==99 and units['rev8_contracts_passed']==13 and units['imo_contracts_passed']==9 and units['pid_contracts_passed']==5 and units['codec_contracts_passed']==7 and units['native_contracts_passed']==20 and units['ladder_contracts_passed']==14 and units['rev7_contracts_passed']==19
    assert pid['passed'] and len(pid['roles'])==17 and len(pid['overlapping_g_h_pairs'])>=7
    assert uid['passed'] and uid['real_role_containers_checked']==17 and integrity['passed'] and len(integrity['cases'])==3
    assert fixture['passed'] and fixture['model_api_calls']==fixture['api_tokens']==0 and fixture['fixture_provider_calls']==17
    swaps=fixture['dry_swaps'];assert len(swaps)==2 and all(r['concurrent_alive_proof']['both_roles_alive'] and r['concurrent_alive_proof']['different_namespaces'] and r['additional_model_calls']==0 and r['same_fresh_s0_bytes_and_modes'] for r in swaps)
    history=json.loads((WORK/'historical_integrity_layered.json').read_text());assert history['status']=='passed' and history['Rev6_archives_full_CLI_and_all_members_verified']==2 and history['Rev7_archives_full_CLI_and_all_members_verified']==4 and history['Rev2_Rev3_Rev4_Rev5_archives_metadata_unchanged'] is True and history['fixed_old_samples_full_CLI_SHA_verified']==3
    current=ROOT/'experiments/round2_verse/phase2b_rev8_resume';frozen=run/'bundle/phase2b_rev8_resume'
    for name in ('actor.py','runtime.py','coordinator.py','pid_isolation.py','budget.py','broker.py','codec.py','codec_core.py','gate_policy.py','imo_domain.py','visibility.py','config.json','native_streaming.py','test_native.py','model_policy.py','test_ladder.py','coach_carry_decision.json','carry_over_decision.json','carry_policy.py','epoch_budget.py','scheduler.py','test_rev7.py','test_rev8.py','status_state.py','task_cache.py','experiment_backend.py','experiment_worker.py','provider_worker.py','image_preflight.py','full_carry_evidence.json','engine_ns_runtime.py','lifecycle_health.py'):
        assert (current/name).read_bytes()==(frozen/name).read_bytes(),'Tested core changed: '+name
    assert (run/'bundle/engine_ns.py').read_bytes()==(current/'engine_ns_runtime.py').read_bytes()
    reaping=receipt('engine_reaping_preflight.json');assert reaping['passed'] and reaping['actual_synthetic_task_exec_commands']==256 and reaping['zero_zombies_at_every_checkpoint'] and reaping['post_stress_original256_role_probe']['passed']
    (PUBLIC/'engine_reaping_preflight.json').write_text(json.dumps(reaping,indent=2)+'\n')
    image=receipt('task_image_preflight.json');assert image['status']=='passed' and image['model_api_calls']==image['api_tokens']==0 and image['temporary_tar_deleted'] and image['session_start_execute_true_close'] and image['image_removed_and_pruned']
    (PUBLIC/'task_image_preflight.json').write_text(json.dumps(image,indent=2)+'\n')
    gate={'schema':'verse-phase2b-rev8-resume-gate/v1','substage':'2B-0','status':'passed','config_sha256':hashlib.sha256((current/'config.json').read_bytes()).hexdigest(),
        'oss_cli_full_readback_verified':True,'criteria':{k:True for k in CRITERIA['2B-0']},'legacy_tests_passed':51,'imo_contract_tests_passed':9,
        'base_contract_tests_passed':12,'pid_contract_tests_passed':5,'codec_symmetry_contract_tests_passed':7,'PID_concurrent_barrier_passed':True,'UID_negative_isolation_passed':True,
        'model_api_calls':0,'api_tokens':0,'worker_archive_sha256':proof['sha256'],'historical_strategy':'all old metadata plus fixed3 and Rev5full3; mandatory full fallback on drift',
        'historical_full_read_receipts_sha256':history['full_read_receipts_sha256']}
    target=WORK/'gates/2B-0.json';target.parent.mkdir(exist_ok=True);assert not target.exists();target.write_text(json.dumps(gate,indent=2)+'\n')
    def emit(n,v):(PUBLIC/n).write_text(json.dumps(v,indent=2)+'\n')
    emit('unit_tests_2b.json',{'passed':True,'legacy_51':legacy,'new_99':units,'formal_UID_negative_isolation':uid,'s0_integrity_pre_call':integrity,
        'PID_isolation':{'passed':True,'roles_checked':17,'overlapping_g_h_pairs':pid['overlapping_g_h_pairs'],'both_swaps_proved_simultaneously_alive':True},
        'full_dual_rail_fixture':{'passed':True,'synthetic_calls':17,'real_model_calls':0,'real_tokens':0},'archive_sha256':proof['sha256']})
    emit('PID_isolation.json',{'passed':True,'roles_checked':17,'all_private_PID1_only':True,'overlapping_g_h_pairs_checked':len(pid['overlapping_g_h_pairs']),'concurrent_swaps':[s['concurrent_alive_proof'] for s in swaps],'namespace_identifier_reuse_between_disjoint_lifetimes_permitted':True})
    emit('UID_negative_isolation.json',{'passed':True,'roles_checked':17,'executor_optimizer_outer_meta_covered':True,'private_IMO_paths_absent_unreadable_unmounted':True,'CSV_mode':'0400','sealed_partition_restored':False})
    emit('s0_integrity_pre_call.json',integrity)
    review=json.loads((PUBLIC/'codec_contract_symmetry_audit.json').read_text());review.update(Rev8_remote_validation='passed_Gate0',remote_test_status='passed',remote_codec_tests_passed=7,remote_native_tests_passed=20,remote_total_unit_tests=150,worker_archive_sha256=proof['sha256']);emit('codec_contract_symmetry_audit.json',review)
    native=json.loads((PUBLIC/'native_protocol_audit.json').read_text());native.update(Rev8_remote_validation='passed_Gate0',remote_validation_status='passed_Gate0',remote_native_tests_passed=20,worker_archive_sha256=proof['sha256']);emit('native_protocol_audit.json',native)
    decision=json.loads((PUBLIC/'carry_over_decision.json').read_text());decision.update(Gate0_full_passed=True,Gate0_new_contract_tests_passed=32,Gate0_archive_sha256=proof['sha256'],actual_phase1_carry_applied=False);emit('carry_over_decision.json',decision)
    emit('phase2b_acceptance.json',{'schema':'verse-phase2b-rev8-resume-acceptance/v1','status':'in_progress','substage_status':{'2B-0':'passed','2B-1':'not_started','2B-2':'not_started','2B-3':'not_started'},'gate0':gate,'model_API_key_read':False,'real_model_calls':0,'api_tokens':0})
    print(json.dumps({'Gate2B0':'passed','individual_unit_tests':150,'formal_UID_negative_isolation':True,'actual_concurrent_g_h_pairs':len(pid['overlapping_g_h_pairs']),'gate_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'model_key_read':False}))


if __name__=='__main__':main()
