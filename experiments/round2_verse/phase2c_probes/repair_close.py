"""Close the zero-token engineering checks without replacing the initial stop-loss."""

from collections import Counter
from hashlib import sha256
import json

from .deliver import archive_evidence, retrieve
from ..phase2b_rev8_resume.pid_isolation import overlapping_pairs
from .history import NAME, PREFIX, PUBLIC, WORK, direct_store, read, write
from .p0_control import FROZEN, RUN, sha, prior_shutdown
from .rock_control import RUN as ROCK
from ..phase2b_rev8_relaunch.control import TERMINAL

OUTPUT = PUBLIC


def verify_rounds(result):
    receipts = [f'd0/checkpoints/round-{i}/receipt.json' for i in range(1, 7)]
    files = retrieve(RUN, ['round_roles.private.json', *receipts])
    assert [sha256(files[name]).hexdigest() for name in receipts] == result['checkpoint_receipt_sha256']
    trace = json.loads(files['round_roles.private.json'])
    assert len(trace) == 6
    checks = []
    previous = None
    for index, (name, item) in enumerate(zip(receipts, trace), 1):
        row = json.loads(files[name])
        assert row['round'] == item['round'] == index
        assert row['admitted'] == (row['candidate_score'] > row['prior_score'])
        assert row['validation_score'] == max(row['prior_score'], row['candidate_score'])
        assert (row['h_sha256'] != row['h_previous']) == row['admitted']
        assert row['g_sha256'] != row['g_previous'] and not row['security_issues']
        if previous:
            assert previous['h_sha256'] == row['h_previous'] and previous['g_sha256'] == row['g_previous']
            assert previous['validation_score'] == row['prior_score']
        previous = row
        records = item['role_records']
        assert Counter(r['role'] for r in records) == {'optimizer': 1, 'executor': 12, 'outer_meta': 1}
        assert all(r['status'] == 'completed' and r['container_exit_code'] == 0 for r in records)
        assert len(overlapping_pairs(records, records[0]['host_pid_namespace'])) == 7
        assert item['synthetic_calls'] == 30
        checks.append({'round': index, 'admitted': row['admitted'], 'synthetic_score': row['candidate_score'],
                       'retained_score': row['validation_score'], 'verified_role_exits': len(records)})
    return checks


def main():
    prior_shutdown()
    runs = sorted(path.parent for path in WORK.glob('*/task.json'))
    assert {path.name for path in runs} == {'p0-regression-v4', 'p0-regression-v5', 'p0-rock-gate-v3', 'p0-rock-gate-v4', RUN.name}
    tasks = []
    store = direct_store()
    for path in runs:
        plan, platform, state, receipt = [read(path / name) for name in (
            'plan.json', 'platform-check.json', 'latest-status.json', 'cli_verified_receipt.json')]
        assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{path.name}/'
        assert platform['task_id'] == read(path / 'task.json')['task_id']
        assert platform['status'] in TERMINAL and state['terminal']
        assert not plan['model_calls_authorized'] and not state['model_key_read']
        assert state['model_api_calls'] == state['api_tokens'] == 0
        assert receipt['key'] == plan['results_key'] and receipt['sha256'] == state['artifact']['sha256']
        if 'envelope_key' in plan:
            assert not store.object_exists(plan['envelope_key'])
            assert read(path / 'handoff_cleanup.json')['encrypted_objects_remaining'] == 0
            assert read(path / 'independent_shutdown.json')['active_counts'] == [0, 0, 0]
            assert read(path / 'verified_gate.json')['remaining_active_instances'] == 0
        else:
            assert state['engine_namespace_stopped']
            assert all(sha(path / 'bundle' / name) == expected for name, expected in FROZEN.items())
        tasks.append({'task_id': platform['task_id'], 'status': platform['status'],
                      'cli_exit_code': platform['exit_code'], 'worker_exit_code': state['exit_code'],
                      'run': path.name, 'worker_archive_sha256': receipt['sha256'],
                      'members': receipt['members']})
    gate = read(ROCK / 'verified_gate.json')
    assert gate['status'] == 'passed' and gate['selected_swe_backend'] == 'rock_sandbox'
    assert gate['nebula_direct_rock_api'] and gate['three_simultaneously_alive']
    assert len(gate['verified_auto_clear_seconds']) == 3 and min(gate['verified_auto_clear_seconds']) >= 3600
    assert all(row['file_matches'] and row['marker_in_patch'] and row['readback'] for row in gate['sessions'])
    assert all(len(logs) == 6 and all(not item['exit_code'] for item in logs) for logs in gate['log_verification'])
    gate['independent_shutdown'] = read(ROCK / 'independent_shutdown.json')
    original = WORK / 'p0-regression-v4'
    events = read(original / 'fixture_events.private.json')
    assert [row['state'] for row in events] == ['settled'] * 5 + ['unknown']
    assert all(row['role'] == 'optimizer' for row in events)
    assert not (WORK / 'paid-probes-v1').exists()
    receipt = archive_evidence(runs, repair=True)
    assert receipt['worker_archives_fully_reverified'] == len(runs)
    OUTPUT.mkdir(exist_ok=True)
    write(OUTPUT / 'delivery_archive.json', receipt)
    write(OUTPUT / 'rock_production_gate.json', gate)
    write(OUTPUT / 'repair_history.json', read(WORK / 'repair_history.json'))
    write(OUTPUT / 'final_process_shutdown.json', {
        'all_nebula_terminal': True, 'nebula_tasks': tasks, 'remaining_rock_instances': 0,
        'remaining_temporary_credential_objects': 0, 'model_key_read': False,
        'model_calls': 0, 'model_tokens': 0, 'paid_stages_started': [],
        'phase2c_1_evolution_authorized': False, 'sealed_test_model_eval_authorized': False,
    })
    if read(RUN / 'platform-check.json')['status'] == 'SUCCESS':
        result = read(RUN / 'verified_regression.json')
        assert result['status'] == 'passed' and result['historical_regression_passed'] == 162
        assert result['rounds_completed'] == 6 and result['resume_recomputed'] == 0
        assert result['admissions'] == result['rollbacks'] == 3
        assert result['actor_count'] == 84 and result['verified_overlapping_g_h_pairs'] == 42
        assert result['admission_sequence'] == [True, False] * 3
        assert result['new_local_contract_tests'] == 12
        assert len(result['dual_audits']) == 6 and not any(x['security_issues'] for x in result['dual_audits'])
        result['independent_readback'] = verify_rounds(result)
        write(OUTPUT / 'phase2c1_orchestrator_preflight.json', result)
        write(OUTPUT / 'p0_acceptance.json', {
            'p0': 'passed', 'scope': 'zero_token_preflight_only',
            'selected_swe_backend': gate['selected_swe_backend'], 'paid_probes_authorized': False,
            'authorizations': dict.fromkeys(('stage1c_authorized', 'verse_full_evolution_authorized',
                                             'phase2c_1_evolution_authorized',
                                             'sealed_test_model_eval_authorized'), False),
            'prior_repair_archive_sha256': [read(PUBLIC / name / 'delivery_archive.json')['sha256']
                                            for name in ('p0_repair', 'p0_revalidation')],
            'verified_delivery_sha256': receipt['sha256'],
        })
    else:
        assert read(RUN / 'platform-check.json')['status'] == 'FAILED'
        status = read(RUN / 'latest-status.json')
        write(OUTPUT / 'phase2c1_orchestrator_preflight.json', {
            'status': 'stop_loss_failed', 'rounds_planned': 6,
            'rounds_completed': status.get('committed_rounds', 0),
            'failed_step': status['step'], 'error_type': status.get('error_type'),
            'model_calls': 0, 'model_key_read': False,
        })
    print(receipt)


if __name__ == '__main__':
    main()
