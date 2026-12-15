"""Qualify stages from the verified archive, including an exact ledger chain."""
import shutil
import time

from ..phase2b_rev8_relaunch.qualify import CONTRACTS, qualify_carry
from ..phase2b_rev9.qualify import verified_member
from .admission import authorize_provider, config, gate_policy_source, load_policy
from .common import (CALIBRATION_SHA, CAPS, LIMIT, PACKAGE, PRIOR_CONFIRMED, PRIOR_PUBLIC, PRIOR_RESERVED,
                     PRIOR_SIZE, PUBLIC, REVIEW_ARCHIVES, REVIEW_LEDGER_SHA,
                     REV9_PUBLIC, STAGE3_AVAILABLE, WORK, ZERO, read, sha, write)
from .prepare_zero import assert_frozen

PASS = 'passed'


def gates_for(stage):
    stages = list(CAPS)
    return {previous: WORK / 'gates' / f'{previous}.json' for previous in stages[:stages.index(stage)]}


def evidence(run):
    status = read(run / 'latest-status.json')
    official = read(run / 'platform-check.json')
    proof = read(run / 'cli_verified_receipt.json')
    index = read(run / 'verified_archive_member_sha256.json')
    assert status['terminal'] and official['status'] in ('SUCCESS', 'FAILED', 'KILLED', 'STOPPED')
    assert proof['sha256'] == status['artifact']['sha256']
    assert proof['all_member_sha256_verified'] and proof['oss_cli_full_readback_verified']
    plan = read(run / 'plan.json')
    for name, digest in plan['source_manifest']['files'].items():
        assert sha(run / 'bundle' / name) == digest == index['output/reviewed-source-snapshot/' + name]['sha256']
    assert_frozen(run / 'bundle')
    return status, official, proof, index


def publish_verified(run, index, name, public_name=None):
    if 'output/' + name in index:
        item = verified_member(run, index, name)
        write(PUBLIC / (public_name or name.replace('.private.json', '.json')), item)
        return item
    return None


def stop(stage, reason, proof):
    path = PUBLIC / 'phase2b_acceptance.json'
    acceptance = read(path) if path.exists() else {
        'model_API_key_read': False, 'substage_status': dict.fromkeys(CAPS, 'not_admitted'),
    }
    stop_loss = {'status': 'failed', 'failed_gate': stage, 'reason': reason, 'no_automatic_rerun': True,
                 'worker_archive_sha256': proof['sha256'], 'checked_unix': time.time()}
    acceptance['status'] = 'failed'
    acceptance['substage_status'][stage] = 'failed'
    acceptance['stop_loss'] = stop_loss
    write(WORK / 'STOP_LOSS.json', stop_loss)
    write(path, acceptance)
    print(f'{stage} failed. Subsequent stages are closed.')


def gate(stage, proof, **items):
    config_path = WORK / 'paid_config.json'
    policy = load_policy(WORK / 'rev12_gate_policy.py')
    value = {
        'schema': 'verse-phase2b-rev8-resume-gate/v1', 'status': PASS, 'substage': stage,
        'config_sha256': sha(config_path), 'rev12_budget_approval_sha256': sha(PUBLIC / 'approved_budget_policy.json'),
        'oss_cli_full_readback_verified': True, 'worker_archive_sha256': proof['sha256'],
        'criteria': dict.fromkeys(sorted(policy.CRITERIA[stage]), True), **items,
    }
    path = WORK / 'gates' / f'{stage}.json'
    assert not path.exists()
    write(path, value)
    return value


def zero():
    status, official, proof, index = evidence(ZERO)
    assert status['model_api_calls'] == status['api_tokens'] == 0
    records = {}
    for name in (
        'approved_budget_preflight.json', 'imo_rev9_autopsy.json', 's0_calibration_swe.private.json',
        'engine_reaping_preflight.json', 'task_image_preflight.json', 'rev12_domain_routing.json',
        'frozen-s0-imo-manifest.json', 'rev12_timeouts_preflight.json',
    ):
        records[name] = publish_verified(ZERO, index, name)
    for name, digest in CONTRACTS.items():
        assert sha(REV9_PUBLIC / name) == digest == sha(PRIOR_PUBLIC / name)
        shutil.copyfile(REV9_PUBLIC / name, PUBLIC / name)
    shutil.copyfile(REV9_PUBLIC / 'swe_extended_compat.json', PUBLIC / 'swe_extended_compat.json')
    if status['exit_code'] or official['status'] != 'SUCCESS':
        reason = status.get('error_message', 'Zero-Token CPU worker failed')
        member = 'output/rev12-offline-autopsy-and-budget.log'
        log = ZERO / 'verified_metadata' / member.removeprefix('output/')
        if member in index and log.is_file():
            assert sha(log) == index[member]['sha256']
            if 'sqlite3.ProgrammingError: Cannot operate on a closed database.' in log.read_text():
                reason = 'Rev12 budget preflight closed the SQLite connection before its context manager exited'
                write(PUBLIC / 'failure_diagnostic.json', {
                    'stage': '2B-0', 'operation': 'rev12-offline-autopsy-and-budget',
                    'root_cause': reason, 'verified_log_member': member,
                    'verified_log_sha256': index[member]['sha256'],
                    'worker_archive_sha256': proof['sha256'], 'platform_status': official['status'],
                    'autopsy_completed': records['imo_rev9_autopsy.json'] is not None,
                    'budget_preflight_certified': False, 'new_150_test_run_reached': False,
                    'automatic_rerun': False,
                    'model_api_key_read': False, 'new_model_calls': 0, 'new_tokens': 0,
                })
        stop('2B-0', reason, proof)
        return
    for flag in ('gate_2b0_passed', 'rev12_autopsy_budget_and_domain_preflight_passed',
                 'PID_private_and_overlap_passed', 'UID_negative_isolation_passed', 's0_integrity_pre_call_passed',
                 'full_dual_rail_fixture_passed', 'task_image_preflight_passed', 'namespace_cleanup_preserved_evidence'):
        assert status[flag]
    legacy = verified_member(ZERO, index, 'unit_tests.json')
    new = verified_member(ZERO, index, 'unit_tests_2b.new.json')
    assert legacy['passed'] and legacy['tests_run'] == 51 and new['passed'] and new['tests_run'] == 99
    assert new['imo_contracts_passed'] == 9
    pid = verified_member(ZERO, index, 'PID_isolation.json')
    uid = verified_member(ZERO, index, 'UID_negative_isolation.json')
    assert pid['passed'] and pid['all_roles_private_pid1_only'] and uid['passed']
    assert len(pid['roles']) == uid['real_role_containers_checked'] == 17
    assert len(pid['overlapping_g_h_pairs']) >= 7
    write(PUBLIC / 'unit_tests_2b.json', {'passed': True, 'legacy_51': legacy, 'new_99': new, 'total': 150,
                                        'private_roles': 17, 'overlapping_g_h_pairs': len(pid['overlapping_g_h_pairs']),
                                        'worker_archive_sha256': proof['sha256']})
    reap, image = (records[name] for name in ('engine_reaping_preflight.json', 'task_image_preflight.json'))
    assert reap['passed'] and reap['actual_synthetic_task_exec_commands'] == 256
    assert reap['zero_zombies_at_every_checkpoint'] and reap['post_stress_original256_role_probe']['passed']
    assert image['status'] == PASS and image['temporary_tar_deleted'] and image['image_removed_and_pruned']
    budget = records['approved_budget_preflight.json']
    migration = budget['migration']
    assert budget['status'] == PASS and budget['subcaps'] == CAPS and budget['global_limit'] == LIMIT
    assert migration['before_rows_sha256'] == migration['after_rows_sha256']
    assert migration['approval_sha256'] == sha(PUBLIC / 'approved_budget_policy.json')
    assert migration['prior_calls'] == PRIOR_SIZE and migration['historical_reserved_tokens'] == PRIOR_RESERVED
    assert migration['prior_confirmed_tokens'] == PRIOR_CONFIRMED
    assert migration['prior_ledger_member_sha256'] == REVIEW_LEDGER_SHA
    assert migration['initial_2b3_remaining_tokens'] == budget['exact_remaining_2b3_admitted'] == STAGE3_AVAILABLE
    assert budget['one_token_over_remaining_2b3_rejected'] == STAGE3_AVAILABLE + 1
    assert budget['2b2_new_request_rejected'] and budget['history_rows_unchanged'] and budget['ledger_connections_closed']
    timeout_proof = records['rev12_timeouts_preflight.json']
    assert timeout_proof == read(ZERO / 'static-preflight.json')['timeout_contract']
    assert timeout_proof['optimizer'] == 14400 and timeout_proof['outer_meta'] == 3600
    assert timeout_proof['validation_aggregate_RPC_seconds'] == 10800
    archive = records['imo_rev9_autopsy.json']
    assert archive['episodes'] == len(archive['usage_by_ordinal']) == 10 and archive['invalid_label_shapes'] == 9
    route = records['rev12_domain_routing.json']
    imo_manifest = records['frozen-s0-imo-manifest.json']
    assert route['status'] == PASS and route['exact_three_line_imo_prompt']
    assert read(ZERO / 'bundle/frozen-s0-imo-manifest.json') == imo_manifest
    assert {r['domain']: r['s0_tree_sha256'] for r in route['swaps']} == {
        'swe': read(ZERO / 'bundle/frozen-s0-manifest.json')['tree_sha256'], 'imo_grading': imo_manifest['tree_sha256'],
    }
    assert all(r['same_fresh_s0_bytes_and_modes'] and r['both_roles_alive'] and r['different_PID_namespaces']
               and r['new_model_calls'] == 0 for r in route['swaps'])
    history = read(WORK / 'archive_receipts.json')
    assert len(history) == 30
    carry = qualify_carry(history)
    assert carry['prior_solver_lock']['model'] == 'qwen3.7-plus-2026-05-26'
    assert carry['coach_result_carried'] and carry['optional_diagnostics_carried']
    assert carry['optional_formal_evolution'] == 'fail_closed_pending_human_review'
    write(PUBLIC / 'carry_over_decision.json', {**carry, 'new_model_api_calls': 0, 'new_api_tokens': 0})
    imo_source = read(WORK / 'reviewed_imo_carry.json')
    reviewed_ledger = read(WORK / 'reviewed_ledger.json')
    assert reviewed_ledger['all_ledger_rows_sha256'] == migration['after_rows_sha256']
    assert imo_source['archive_sha256'] == REVIEW_ARCHIVES['verse-rev11-imo-v1']
    assert imo_source['frozen_manifest_sha256'] == sha(ZERO / 'bundle/frozen-s0-imo-manifest.json')
    assert all(any(row['sha256'] == digest and row['all_member_sha256_verified'] for row in history)
               for digest in (CALIBRATION_SHA, imo_source['archive_sha256'], reviewed_ledger['archive_sha256']))
    swe = records['s0_calibration_swe.private.json']
    assert swe['human_headroom_waiver'] and swe['swe_officially_graded'] == 8 and swe['swe_official_passes'] == 4
    assert swe['bounded_full10_range'] == [0.4, 0.6] and swe['new_calls'] == 0
    assert swe['source_archive_sha256'] == CALIBRATION_SHA
    imo = imo_source['metrics']
    assert imo['passed'] and imo['n'] == 10 and imo['confirmed_tokens'] == 61_520
    write(PUBLIC / 's0_calibration_imo.json', {
        **imo, 'archived_model_calls': imo['new_calls'], 'archived_confirmed_tokens': imo['confirmed_tokens'],
        'new_calls': 0, 'new_confirmed_tokens': 0, 'zero_token_carry': True,
        'source_archive_sha256': imo_source['archive_sha256'],
    })
    write(WORK / 'paid_config.json', config())
    (WORK / 'rev12_gate_policy.py').write_text(gate_policy_source())
    receipts = {
        '2B-0': gate('2B-0', proof, model_api_calls=0, api_tokens=0, legacy_tests_passed=51, imo_contract_tests_passed=9,
                    history_rows_sha256=migration['after_rows_sha256'], continued_ledger_rows=PRIOR_SIZE),
        '2B-1': gate('2B-1', proof, model_api_calls=0, api_tokens=0, solver_lock=carry['prior_solver_lock']),
        '2B-2': gate('2B-2', {'sha256': imo_source['archive_sha256']}, model_api_calls=0, api_tokens=0, new_model_calls=0,
                    zero_token_carry=True, archived_model_calls=10, archived_confirmed_tokens=61520,
                    human_headroom_waiver=True, swe_officially_graded=8, imo=imo,
                    swe_source_archive_sha256=CALIBRATION_SHA, verified_ledger_member_sha256=REVIEW_LEDGER_SHA,
                    all_ledger_rows_sha256=reviewed_ledger['all_ledger_rows_sha256']),
    }
    paths = gates_for('2B-3')
    authorize_provider(WORK / 'paid_config.json', '2B-3', paths, {stage: sha(path) for stage, path in paths.items()})
    write(PUBLIC / 'phase2b_acceptance.json', {'status': 'in_progress', 'model_API_key_read': False,
          'substage_status': {'2B-0': PASS, '2B-1': PASS, '2B-2': PASS, '2B-3': 'not_started'}, 'gates': receipts})
    print('2B-0 passed; 2B-1 and 2B-2 carried by SHA at zero Tokens. Gate chain admits only 2B-3.')


if __name__ == '__main__':
    zero()
