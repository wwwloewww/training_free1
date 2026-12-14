"""Issue Rev9 gate receipts from independently verified zero-Token evidence."""
import json
import shutil
import time

from ..phase2b_rev8_resume.carry_policy import FIVE
from ..phase2b_rev8_relaunch.qualify import CONTRACTS, qualify_carry
from .admission import PACKAGE, authorize_provider, config, gate_policy_source, load_policy
from .common import CALIBRATION_SHA, CAPS, PRIOR_PUBLIC, PUBLIC, WORK, ZERO, read, sha, write


def verified_member(run, index, name):
    path = run / 'verified_metadata' / name
    assert index['output/' + name] == {'type': 'file', 'sha256': sha(path), 'bytes': path.stat().st_size}
    return read(path)


def main():
    state = read(ZERO / 'latest-status.json')
    official = read(ZERO / 'platform-check.json')
    proof = read(ZERO / 'cli_verified_receipt.json')
    assert state['terminal'] and official['status'] in ('SUCCESS', 'FAILED', 'KILLED')
    assert state['model_api_calls'] == state['api_tokens'] == 0
    assert proof['sha256'] == state['artifact']['sha256'] and proof['all_member_sha256_verified'] and proof['oss_cli_full_readback_verified']
    index = read(ZERO / 'verified_archive_member_sha256.json')
    plan = read(ZERO / 'plan.json')
    bundle = ZERO / 'bundle'
    for name, digest in plan['source_manifest']['files'].items():
        path = bundle / name
        assert sha(path) == digest == index['output/reviewed-source-snapshot/' + name]['sha256']
    assert all(sha(bundle / PACKAGE / name) == digest for name, digest in FIVE.items())
    assert all(sha(PRIOR_PUBLIC / name) == digest for name, digest in CONTRACTS.items())
    assert sha(bundle / PACKAGE / 'generic_coach.txt') == CONTRACTS['generic_coach.txt']
    public_names = ('approved_budget_preflight.json', 'task_image_preflight.json', 'engine_reaping_preflight.json',
                    's0_calibration_swe.private.json', 's0_calibration_imo.private.json')
    observed = {}
    for name in public_names:
        if 'output/' + name in index:
            observed[name] = verified_member(ZERO, index, name)
            write(PUBLIC / name.replace('.private.json', '.json'), observed[name])
    for name in (*CONTRACTS, 'swe_extended_compat.json'):
        shutil.copyfile(PRIOR_PUBLIC / name, PUBLIC / name)
    failed = state['exit_code'] != 0 or official['status'] != 'SUCCESS'
    if failed and 's0_calibration_imo.private.json' not in observed:
        failed_gate = '2B-2' if 's0_calibration_swe.private.json' in observed else '2B-0'
        stop = {'status': 'failed', 'failed_gate': failed_gate, 'reason': state.get('error_message'),
                'worker_archive_sha256': proof['sha256'], 'new_calls': 0, 'checked_unix': time.time()}
        write(WORK / 'STOP_LOSS.json', stop)
        write(PUBLIC / 'phase2b_acceptance.json', {'status': 'failed', 'stop_loss': stop, 'model_API_key_read': False,
              'substage_status': {stage: 'failed' if stage == failed_gate else 'not_admitted' for stage in CAPS}})
        print(json.dumps(stop))
        return
    legacy = verified_member(ZERO, index, 'unit_tests.json')
    new = verified_member(ZERO, index, 'unit_tests_2b.new.json')
    assert legacy['passed'] and legacy['tests_run'] == 51 and new['passed'] and new['tests_run'] == 99
    assert new['imo_contracts_passed'] == 9
    if not failed:
        assert state['new_units_and_fixture_passed'] and state['rev9_offline_calibration_passed']
    for flag in ('PID_private_and_overlap_passed','UID_negative_isolation_passed','s0_integrity_pre_call_passed',
                 'full_dual_rail_fixture_passed','task_image_preflight_passed','namespace_cleanup_preserved_evidence'):
        assert state[flag]
    scope = read(ZERO / 'static-preflight.json')
    assert scope['AF_UNIX_max_checked_path_bytes'] == 88
    reap = observed['engine_reaping_preflight.json']
    assert reap['passed'] and reap['actual_synthetic_task_exec_commands'] == 256
    assert reap['zero_zombies_at_every_checkpoint'] and reap['post_stress_original256_role_probe']['passed']
    image = observed['task_image_preflight.json']
    assert image['status'] == 'passed' and image['temporary_tar_deleted'] and image['image_removed_and_pruned']
    budget = observed['approved_budget_preflight.json']
    assert budget['status'] == 'passed' and budget['tests_passed'] == 6 and all(budget['tests'].values())
    assert budget['global_limit'] == 50_000_000 and budget['subcaps'] == CAPS and budget['production_new_calls'] == 0
    migrated = budget['migration']
    assert migrated['prior_calls'] == 1721 and migrated['prior_confirmed_tokens'] == 14_585_042
    assert migrated['historical_reserved_tokens'] == 300_000 and migrated['historical_rows_byte_exact']
    assert migrated['before_rows_sha256'] == migrated['after_rows_sha256']
    assert migrated['approval_sha256'] == sha(PUBLIC / 'approved_budget_policy.json')
    write(PUBLIC / 'unit_tests_2b.json', {'legacy_51': legacy, 'new_99': new, 'socket_path_bytes': 88,
          'passed': True, 'worker_archive_sha256': proof['sha256']})
    history = read(PUBLIC / 'historical_integrity.json')
    assert history['status'] == 'passed' and history['archive_receipts_sha256'] == sha(WORK / 'archive_receipts.json')
    carry = qualify_carry(read(WORK / 'archive_receipts.json'))
    assert carry['prior_solver_lock']['model'] == 'qwen3.7-plus-2026-05-26'
    carry.update(new_model_api_calls=0, new_api_tokens=0)
    write(PUBLIC / 'carry_over_decision.json', carry)
    imo = observed['s0_calibration_imo.private.json']; swe = observed['s0_calibration_swe.private.json']
    assert imo['n'] == 10
    assert imo['offline_grader'] and imo['grader_llm_calls'] == 0 and imo['source_archive_sha256'] == CALIBRATION_SHA
    assert swe['human_headroom_waiver'] and swe['swe_officially_graded'] == 8 and swe['swe_official_passes'] == 4
    assert swe['bounded_full10_range'] == [0.40, 0.60] and swe['swe_full10_score'] is None
    assert swe['source_archive_sha256'] == CALIBRATION_SHA
    imo_passed = imo['valid_label_rate'] == 1.0 and 0 < imo['exact_label_accuracy'] < 1
    assert imo['passed'] == imo_passed
    if failed:
        assert not imo_passed, 'A platform or cleanup failure needs a separate diagnosis'
        stop = {'status': 'failed', 'failed_gate': '2B-2', 'reason': 'Frozen IMO valid-label rate below 100%',
                'observed_valid_label_rate': imo['valid_label_rate'], 'required_valid_label_rate': 1.0,
                'observed_accuracy': imo['exact_label_accuracy'], 'normalized_MAE': imo['normalized_MAE'],
                'worker_archive_sha256': proof['sha256'], 'new_calls': 0,
                'new_confirmed_tokens': 0, 'checked_unix': time.time()}
        write(WORK / 'STOP_LOSS.json', stop)
        write(PUBLIC / 'phase2b_acceptance.json', {'status': 'failed', 'stop_loss': stop,
              'substage_status': {'2B-0': 'passed', '2B-1': 'passed', '2B-2': 'failed', '2B-3': 'not_run_failed_prior_gate'},
              'platform_official_status_of_combined_zero_worker': official['status'],
              'stage2b3_admission_issued': False, 'model_API_key_read': False, 'new_model_calls': 0})
        print(json.dumps(stop))
        return
    assert imo_passed
    config_path = WORK / 'micro_config.json'; write(config_path, config())
    policy_path = WORK / 'rev9_gate_policy.py'; policy_path.write_text(gate_policy_source())
    module = load_policy(policy_path); assert module.validate_config(config())
    common = {'schema': 'verse-phase2b-rev8-resume-gate/v1', 'status': 'passed', 'config_sha256': sha(config_path),
              'rev9_budget_approval_sha256': migrated['approval_sha256'], 'oss_cli_full_readback_verified': True,
              'new_model_calls': 0, 'model_api_calls': 0, 'api_tokens': 0, 'worker_archive_sha256': proof['sha256']}
    extras = {'2B-0': {'legacy_tests_passed': 51, 'imo_contract_tests_passed': 9,
                       'history_rows_sha256': migrated['after_rows_sha256']},
              '2B-1': {'solver_lock': carry['prior_solver_lock']},
              '2B-2': {'human_headroom_waiver': True, 'swe_officially_graded': 8, 'imo_officially_graded': 10,
                       'swe_official_passes': 4, 'bounded_full10_range': [0.40, 0.60],
                       'swe_full10_score': None, 'prior_calibration_archive_sha256': CALIBRATION_SHA}}
    gates = {}
    for stage, data in extras.items():
        gate = {**common, **data, 'substage': stage, 'criteria': dict.fromkeys(sorted(module.CRITERIA[stage]), True)}
        path = WORK / 'gates' / f'{stage}.json'; assert not path.exists(); write(path, gate); gates[stage] = path
    authorize_provider(config_path, '2B-3', gates, {stage: sha(path) for stage, path in gates.items()})
    write(PUBLIC / 'phase2b_acceptance.json', {'status': 'in_progress', 'model_API_key_read': False,
          'substage_status': {'2B-0': 'passed', '2B-1': 'passed', '2B-2': 'passed', '2B-3': 'not_started'},
          'gates': {stage: read(path) for stage, path in gates.items()}, 'model_calls_before_2B3': 0})
    print(json.dumps({'gates_passed': list(gates), 'IMO': {k: imo[k] for k in ('n','exact_label_accuracy','valid_label_rate','normalized_MAE')},
                     'SWE_frozen_range': swe['bounded_full10_range'], 'new_model_calls': 0}))


if __name__ == '__main__':
    main()
