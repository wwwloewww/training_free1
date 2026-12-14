"""Issue formal gate receipts after independently checking archived evidence."""
import argparse
import io
import json
import tarfile

from ..phase2b_rev8_resume import carry_policy, gate_policy, history_layered
from ..phase2b_rev8_resume.approved_policy_candidate import gate_policy as approved_policy
from .history import BUDGET_RUN
from .prepare_gate import APPROVAL_SHA, PUBLIC, ROOT, RUN, WORK, read, sha, write

SOURCE = ROOT / 'experiments/round2_verse/phase2b_rev8_resume'
PREVIOUS = ROOT / 'results/round2_verse/phase2b_rev8_resume'
CANDIDATE = SOURCE / 'approved_policy_candidate'
POLICY_OVERLAYS = ('config.json', 'gate_policy.py', 'epoch_budget.py',
                   'approved_policy_migration.py', 'approved_budget_policy.json')
CONTRACTS = {
    'generic_coach.txt': 'dec311aeaec4c10425a19970da9b7fccefd308711cff63f66fa9362ce107cac6',
    'fixed_g_hygiene_audit.json': '806c5ed391a7fa4db81f2194b3953c150333123523fc965f08547220aee16b16',
    'control_start_spec_v2.json': '62065fe3306f2a689054b72a5379316339c08815bcf3bdafda01bdc79f2263b9',
}


def verified(run, name, member_index):
    file = run / 'verified_metadata' / name
    assert member_index['output/' + name] == {
        'type': 'file', 'sha256': sha(file), 'bytes': file.stat().st_size}
    return read(file)


def qualify_policy(receipts):
    proof = read(BUDGET_RUN / 'cli_verified_receipt.json')
    platform = read(BUDGET_RUN / 'platform-check.json')
    assert platform.get('status', platform.get('platform_status')) == 'SUCCESS'
    rows = [r for r in receipts if r['sha256'] == proof['sha256']]
    assert len(rows) == 1 and rows[0]['all_member_sha256_verified']
    index = read(BUDGET_RUN / 'verified_archive_member_sha256.json')
    file = PREVIOUS / 'approved_budget_preflight.json'
    assert index['output/approved_budget_preflight.json']['sha256'] == sha(file)
    evidence = read(file)
    assert evidence['status'] == 'passed' and evidence['tests_passed'] == len(evidence['tests']) == 7
    assert all(test['passed'] for test in evidence['tests'])
    assert evidence['global_limit'] == 20000000 and evidence['subcaps'] == approved_policy.SUBCAPS
    assert evidence['subcaps'] == {'2B-0': 0, '2B-1': 4000000, '2B-2': 13000000, '2B-3': 11000000}
    assert evidence['production_prior_calls'] == 1235 and evidence['production_new_calls'] == 0
    assert evidence['permanent_unknown_reserved_tokens'] == 300000
    assert evidence['model_api_calls'] == evidence['api_tokens'] == 0
    assert sha(CANDIDATE / 'approved_budget_policy.json') == evidence['approval_sha256'] == APPROVAL_SHA
    manifest = read(BUDGET_RUN / 'plan.json')['source_manifest']['files']
    overlays = {name: sha(CANDIDATE / name) for name in POLICY_OVERLAYS}
    for name, digest in overlays.items():
        relative = 'phase2b_rev8_resume/' + name
        assert digest == manifest[relative] == index['output/reviewed-source-snapshot/' + relative]['sha256']
    for name in (*carry_policy.FIVE, 'model_policy.py', 'scheduler.py'):
        assert sha(CANDIDATE / name) == sha(RUN / 'bundle/phase2b_rev8_resume' / name)
    assert overlays['config.json'] == evidence['config_sha256']
    base = read(RUN / 'bundle/phase2b_rev8_resume/config.json')
    base['substage_token_caps']['2B-2'] = 13000000
    base['approved_budget_policy_sha256'] = APPROVAL_SHA
    assert base == read(CANDIDATE / 'config.json') and approved_policy.validate_config(base)
    return proof, evidence, overlays


def qualify_carry(receipts):
    evidence = read(SOURCE / 'full_carry_evidence.json')
    pinned_members = read(WORK / 'carry_member_sha256.json')
    for row in receipts:
        if not row['sha256'].startswith(('0b677583', 'd7df4311')):
            continue
        _, raw = history_layered.full_read(row, True)
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
            if row['layout'] == 'output':
                member = 'output/provider_probes.private.json'
                value = archive.extractfile(member).read()
                assert json.loads(value) == evidence['aggregate']
            else:
                recovery = archive.extractfile('light_results/artifact_status_recovery.json').read()
                assert pinned_members['artifact_status_recovery.json'] == carry_policy.RECOVERY_SHA
                assert json.loads(recovery) == evidence['recovery']
                gate = json.load(archive.extractfile('light_results/phase2b_acceptance.json'))['gate1']
                assert gate['status'] == 'passed' and set(gate['criteria']) == gate_policy.CRITERIA['2B-1']
                assert all(v is True for v in gate['criteria'].values())
    decision = carry_policy.decide_full(carry_policy.hashes(RUN / 'bundle/phase2b_rev8_resume'),
                                       receipts, evidence['aggregate'], evidence['recovery'],
                                       pinned_members['artifact_status_recovery.json'], evidence['approval'])
    assert decision['Gate2B1_entirely_carried'] and all(decision['checks'].values())
    return decision


def runtime_gate(status, proof, members):
    assert status['terminal'] and status['exit_code'] == 0 and status['new_units_and_fixture_passed']
    assert status['model_api_calls'] == status['api_tokens'] == 0
    assert read(RUN / 'platform-check.json')['status'] == 'SUCCESS'
    assert proof['sha256'] == status['artifact']['sha256']
    assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    plan = read(RUN / 'plan.json')
    manifest = plan['source_manifest']['files']
    for name, digest in manifest.items():
        file = RUN / 'bundle' / name
        assert sha(file) == digest
        assert members['output/reviewed-source-snapshot/' + name] == {
            'type': 'file', 'sha256': digest, 'bytes': file.stat().st_size}
    assert all(sha(PREVIOUS / name) == digest for name, digest in CONTRACTS.items())
    assert sha(RUN / 'bundle/phase2b_rev8_resume/generic_coach.txt') == CONTRACTS['generic_coach.txt']
    assert carry_policy.hashes(RUN / 'bundle/phase2b_rev8_resume') == carry_policy.FIVE
    old = verified(RUN, 'unit_tests.json', members)
    tests = verified(RUN, 'unit_tests_2b.new.json', members)
    assert old['tests_run'] == 51 and old['passed']
    assert tests['tests_run'] == 99 and tests['passed'] and tests['failures'] == tests['errors'] == 0
    categories = {'imo': 9, 'pid': 5, 'rev8': 13, 'codec': 7, 'native': 20, 'ladder': 14, 'rev7': 19}
    assert all(tests[name + '_contracts_passed'] == count for name, count in categories.items())
    fixture = verified(RUN, 'phase2b_rev8_resume_dual_rail_fixture.json', members)
    assert fixture['passed'] and fixture['fixture_provider_calls'] == 17
    assert fixture['model_api_calls'] == fixture['api_tokens'] == 0
    assert len(fixture['dry_swaps']) == 2
    for swap in fixture['dry_swaps']:
        assert swap['same_fresh_s0_bytes_and_modes'] and swap['additional_model_calls'] == 0
        assert swap['concurrent_alive_proof']['both_roles_alive']
        assert swap['concurrent_alive_proof']['different_namespaces']
    pid = verified(RUN, 'PID_isolation.json', members)
    assert pid['passed'] and len(pid['roles']) == 17 and len(pid['overlapping_g_h_pairs']) >= 7
    uid = verified(RUN, 'UID_negative_isolation.json', members)
    assert uid['passed'] and uid['real_role_containers_checked'] == 17
    integrity = verified(RUN, 's0_integrity_pre_call.json', members)
    assert integrity['passed'] and len(integrity['cases']) == 3
    image = verified(RUN, 'task_image_preflight.json', members)
    assert image['status'] == 'passed' and image['model_api_calls'] == image['api_tokens'] == 0
    assert image['temporary_tar_deleted'] and image['session_start_execute_true_close'] and image['image_removed_and_pruned']
    assert image['rootless_verified'] and image['untrusted_role_UID_permissions_and_mounts_unchanged']
    assert image['model_key_read'] is False and image['public_registry_access'] is False
    reaping = verified(RUN, 'engine_reaping_preflight.json', members)
    assert reaping['passed'] and reaping['actual_synthetic_task_exec_commands'] == 256
    assert reaping['zero_zombies_at_every_checkpoint'] and reaping['final_health']['zombies'] == []
    after = reaping['post_stress_original256_role_probe']
    assert after['passed'] and after['identity']['nproc'] == [256, 256]
    assert after['identity']['pid'] == 1 and after['identity']['uid'] == 10001
    write(PUBLIC / 'unit_tests_2b.json', {'passed': True, 'legacy_51': old, 'new_99': tests,
                                        'isolated_roles': 17, 'overlapping_pairs': len(pid['overlapping_g_h_pairs']),
                                        'fixture_passed': True, 'integrity_guards_passed': 3,
                                        'worker_archive_sha256': proof['sha256']})
    for name, value in [('task_image_preflight.json', image), ('engine_reaping_preflight.json', reaping)]:
        write(PUBLIC / name, value)
    history = read(PUBLIC / 'historical_integrity.json')
    assert history['status'] == 'passed' and history['full_cli_checks'] == 19
    assert history['archive_receipts_sha256'] == sha(WORK / 'archive_receipts.json')
    return {'schema': 'verse-phase2b-rev8-resume-gate/v1', 'substage': '2B-0', 'status': 'passed',
            'config_sha256': manifest['phase2b_rev8_resume/config.json'],
            'criteria': dict.fromkeys(sorted(gate_policy.CRITERIA['2B-0']), True),
            'legacy_tests_passed': 51, 'imo_contract_tests_passed': 9,
            'oss_cli_full_readback_verified': True, 'worker_archive_sha256': proof['sha256'],
            'model_api_calls': 0, 'api_tokens': 0, 'formal_nebula_task': read(RUN / 'task.json')['task_id']}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--carry-preflight-only', action='store_true')
    args = parser.parse_args()
    receipts = read(WORK / 'archive_receipts.json')
    policy, policy_evidence, overlays = qualify_policy(receipts)
    carry = qualify_carry(receipts)
    if args.carry_preflight_only:
        print(json.dumps({'carry_evidence_verified': True, 'policy_cases_verified': policy_evidence['tests_passed'],
                          '2B-1_gate_issued': False, 'model_calls': 0}))
        return
    assert not (WORK / 'STOP_LOSS.json').exists()
    assert all(not (WORK / 'gates' / name).exists() for name in ('2B-0.json', '2B-1.json'))
    gate = runtime_gate(read(RUN / 'latest-status.json'), read(RUN / 'cli_verified_receipt.json'),
                        read(RUN / 'verified_archive_member_sha256.json'))
    runtime_receipt = WORK / 'gates/2B-0.runtime_5M.json'
    write(runtime_receipt, gate)
    criteria = {**gate['criteria'], 'approved13M_policy_fuse_and_historical_copy_migration': True}
    assert set(criteria) == approved_policy.CRITERIA['2B-0']
    gate.update(criteria=criteria, runtime_gate_original_sha256=sha(runtime_receipt),
                config_sha256=overlays['config.json'], approved_policy_archive_sha256=policy['sha256'],
                approved_policy_tested_source_overrides=overlays, approved_budget_policy_sha256=APPROVAL_SHA)
    write(WORK / 'gates/2B-0.json', gate)
    carry.update(status='passed', actual_phase1_carry_applied=True, Gate0_full_passed=True,
                 Gate0_real_image_lifecycle_passed=True)
    gate1 = {'schema': gate['schema'], 'substage': '2B-1', 'status': 'passed',
             'config_sha256': gate['config_sha256'], 'criteria': dict.fromkeys(sorted(gate_policy.CRITERIA['2B-1']), True),
             'solver_lock': carry['prior_solver_lock'], 'oss_cli_full_readback_verified': True,
             'historical_calls': 1235, 'historical_confirmed_tokens': 5840709,
             'historical_unknown_reservations': 300000, 'historical_charged_tokens': 6140709,
             'new_model_api_calls': 0, 'new_api_tokens': 0, 'carry_over_decision': carry}
    write(WORK / 'gates/2B-1.json', gate1)
    write(PUBLIC / 'carry_over_decision.json', carry)
    write(PUBLIC / 'approved_budget_preflight.json', policy_evidence)
    write(PUBLIC / 'phase2b_acceptance.json', {'status': 'in_progress', 'gate0': gate, 'gate1': gate1,
          'substage_status': {'2B-0': 'passed', '2B-1': 'passed', '2B-2': 'not_started', '2B-3': 'not_started'},
          'model_API_key_read': False, 'model_api_calls': 0, 'api_tokens': 0,
          'global_hard_limit': 20000000, 'current_substage_caps': approved_policy.SUBCAPS})
    for name in ('generic_coach.txt', 'control_start_spec_v2.json', 'fixed_g_hygiene_audit.json',
                 'swe_extended_compat.json', 'approved_budget_policy.json'):
        (PUBLIC / name).write_bytes((PREVIOUS / name).read_bytes())
    print(json.dumps({'2B-0': 'passed', '2B-1': 'passed', 'new_model_calls': 0, 'budget_overlay': overlays}))


if __name__ == '__main__':
    main()
