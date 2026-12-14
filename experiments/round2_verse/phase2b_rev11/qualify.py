"""Qualify stages from the verified archive, including an exact ledger chain."""
import argparse
import math
import shutil
import time

from ..phase2b_rev8_relaunch.qualify import CONTRACTS, qualify_carry
from ..phase2b_rev9.qualify import verified_member
from .admission import authorize_provider, config, gate_policy_source, load_policy
from .common import (CALIBRATION, CAPS, LEDGER, LIMIT, PACKAGE, PRIOR_PUBLIC, PUBLIC,
                     REV9_PUBLIC, WORK, ZERO, read, sha, write)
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
    policy = load_policy(WORK / 'rev11_gate_policy.py')
    value = {
        'schema': 'verse-phase2b-rev8-resume-gate/v1', 'status': PASS, 'substage': stage,
        'config_sha256': sha(config_path), 'rev11_budget_approval_sha256': sha(PUBLIC / 'approved_budget_policy.json'),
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
        'engine_reaping_preflight.json', 'task_image_preflight.json', 'rev11_domain_routing.json',
        'frozen-s0-imo-manifest.json',
    ):
        records[name] = publish_verified(ZERO, index, name)
    for name, digest in CONTRACTS.items():
        assert sha(REV9_PUBLIC / name) == digest == sha(PRIOR_PUBLIC / name)
        shutil.copyfile(REV9_PUBLIC / name, PUBLIC / name)
    shutil.copyfile(REV9_PUBLIC / 'swe_extended_compat.json', PUBLIC / 'swe_extended_compat.json')
    if status['exit_code'] or official['status'] != 'SUCCESS':
        reason = status.get('error_message', 'Zero-Token CPU worker failed')
        member = 'output/rev11-offline-autopsy-and-budget.log'
        log = ZERO / 'verified_metadata' / member.removeprefix('output/')
        if member in index and log.is_file():
            assert sha(log) == index[member]['sha256']
            if 'sqlite3.ProgrammingError: Cannot operate on a closed database.' in log.read_text():
                reason = 'Rev11 budget preflight closed the SQLite connection before its context manager exited'
                write(PUBLIC / 'failure_diagnostic.json', {
                    'stage': '2B-0', 'operation': 'rev11-offline-autopsy-and-budget',
                    'root_cause': reason, 'verified_log_member': member,
                    'verified_log_sha256': index[member]['sha256'],
                    'worker_archive_sha256': proof['sha256'], 'platform_status': official['status'],
                    'autopsy_completed': records['imo_rev9_autopsy.json'] is not None,
                    'budget_preflight_certified': False, 'new_150_test_run_reached': False,
                    'local_fix_applied': 'contextlib.closing owns the connection lifetime; explicit SQL COMMIT and ROLLBACK retained',
                    'corrected_source_nebula_verified': False, 'automatic_rerun': False,
                    'model_api_key_read': False, 'new_model_calls': 0, 'new_tokens': 0,
                })
        stop('2B-0', reason, proof)
        return
    for flag in ('gate_2b0_passed', 'rev11_autopsy_budget_and_domain_preflight_passed',
                 'PID_private_and_overlap_passed', 'UID_negative_isolation_passed', 's0_integrity_pre_call_passed',
                 'full_dual_rail_fixture_passed', 'task_image_preflight_passed', 'namespace_cleanup_preserved_evidence'):
        assert status[flag]
    legacy = verified_member(ZERO, index, 'unit_tests.json')
    new = verified_member(ZERO, index, 'unit_tests_2b.new.json')
    assert legacy['passed'] and legacy['tests_run'] == 51 and new['passed'] and new['tests_run'] == 99
    assert new['imo_contracts_passed'] == 9
    pid = verified_member(ZERO, index, 'PID_isolation.json')
    uid = verified_member(ZERO, index, 'UID_negative_isolation.json')
    fixture = verified_member(ZERO, index, 'phase2b_rev8_resume_dual_rail_fixture.json')
    integrity = verified_member(ZERO, index, 's0_integrity_pre_call.json')
    assert pid['passed'] and pid['all_roles_private_pid1_only']
    assert len(pid['roles']) == uid['real_role_containers_checked'] == 17 and uid['passed']
    assert len(pid['overlapping_g_h_pairs']) >= 7 and len(integrity['cases']) == 3 and integrity['passed']
    assert fixture['passed'] and fixture['fixture_provider_calls'] == 17
    assert fixture['model_api_calls'] == fixture['api_tokens'] == 0
    write(PUBLIC / 'unit_tests_2b.json', {'passed': True, 'legacy_51': legacy, 'new_99': new, 'total': 150,
                                        'actual_private_pid1_roles': 17,
                                        'overlapping_g_h_pairs': len(pid['overlapping_g_h_pairs']),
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
    assert migration['prior_calls'] == 1721 and migration['historical_reserved_tokens'] == 300_000
    continuation = budget['continuation']
    assert continuation['carried_rows'] == 1731 and continuation['settled_synthetic_2b2_rows'] == 10
    assert all(continuation[key] is True for key in (
        'rows_exact', '2b3_reservation_succeeded', '2b2_reservation_rejected', 'ledger_connections_closed',
    ))
    assert all(len(continuation[key]) == 64 for key in ('source_file_sha256', 'before_rows_sha256'))
    archive = records['imo_rev9_autopsy.json']
    assert archive['episodes'] == len(archive['usage_by_ordinal']) == 10 and archive['invalid_label_shapes'] == 9
    route = records['rev11_domain_routing.json']
    imo_manifest = records['frozen-s0-imo-manifest.json']
    assert route['status'] == PASS and route['exact_three_line_imo_prompt']
    assert read(ZERO / 'bundle/frozen-s0-imo-manifest.json') == imo_manifest
    assert {r['domain']: r['s0_tree_sha256'] for r in route['swaps']} == {
        'swe': read(ZERO / 'bundle/frozen-s0-manifest.json')['tree_sha256'], 'imo_grading': imo_manifest['tree_sha256'],
    }
    assert all(r['same_fresh_s0_bytes_and_modes'] and r['both_roles_alive'] and r['different_PID_namespaces']
               and r['new_model_calls'] == 0 for r in route['swaps'])
    carry = qualify_carry(read(WORK / 'archive_receipts.json'))
    assert carry['prior_solver_lock']['model'] == 'qwen3.7-plus-2026-05-26'
    assert carry['coach_result_carried'] and carry['optional_diagnostics_carried']
    assert carry['optional_formal_evolution'] == 'fail_closed_pending_human_review'
    write(PUBLIC / 'carry_over_decision.json', {**carry, 'new_model_api_calls': 0, 'new_api_tokens': 0})
    write(WORK / 'paid_config.json', config())
    (WORK / 'rev11_gate_policy.py').write_text(gate_policy_source())
    receipts = {
        '2B-0': gate('2B-0', proof, model_api_calls=0, api_tokens=0, legacy_tests_passed=51, imo_contract_tests_passed=9,
                    history_rows_sha256=migration['after_rows_sha256']),
        '2B-1': gate('2B-1', proof, model_api_calls=0, api_tokens=0, solver_lock=carry['prior_solver_lock']),
    }
    paths = gates_for('2B-2')
    authorize_provider(WORK / 'paid_config.json', '2B-2', paths, {stage: sha(path) for stage, path in paths.items()})
    write(PUBLIC / 'phase2b_acceptance.json', {'status': 'in_progress', 'model_API_key_read': False,
          'substage_status': {'2B-0': PASS, '2B-1': PASS, '2B-2': 'not_started', '2B-3': 'not_admitted'}, 'gates': receipts})
    print('2B-0 and 2B-1 passed. Gate chain admits the single IMO calibration.')


def calibration():
    status, official, proof, index = evidence(CALIBRATION)
    assert read(CALIBRATION / 'credential-handoff-receipt.json')['encrypted_control_objects_deleted']
    imo = publish_verified(CALIBRATION, index, 's0_calibration_imo.private.json')
    if status['exit_code'] or official['status'] != 'SUCCESS':
        stop('2B-2', status.get('error_message', 'IMO worker failed'), proof)
        return
    ledger = verified_member(CALIBRATION, index, 'ledger_export.json')
    migration = verified_member(CALIBRATION, index, 'ledger_policy_migration.json')
    carry = verified_member(CALIBRATION, index, 'historical_ledger_rows_unchanged.json')
    assert carry['prior_rows'] == 1721 and carry['historical_rows_unchanged']
    assert carry['historical_rows_sha256'] == migration['after_rows_sha256']
    assert migration['before_rows_sha256'] == read(WORK / 'gates/2B-0.json')['history_rows_sha256']
    assert ledger['confirmed_plus_retained_reservations'] <= LIMIT and ledger['revision_unknown_requests'] == 0
    dispatch = verified_member(CALIBRATION, index, 'client_dispatches.json')
    assert status['maximum_active_requests'] == 1 and len(dispatch) == 10
    assert all(row['model'] == imo['solver'] and row['configured_minimum_seconds'] == 1.0 for row in dispatch)
    assert all(row['previous_dispatch_gap_seconds'] >= 1.0 for row in dispatch[1:])
    assert all(math.isfinite(row['monotonic']) for row in dispatch)
    assert verified_member(CALIBRATION, index, 'rejections.json') == []
    assert imo['passed'] and imo['n'] == imo['new_calls'] == ledger['revision_calls'] == 10
    swe = read(PUBLIC / 's0_calibration_swe.json')
    assert swe['human_headroom_waiver'] and swe['swe_officially_graded'] == 8 and swe['swe_official_passes'] == 4
    receipt = gate('2B-2', proof, new_model_calls=10, api_tokens=ledger['revision_confirmed_tokens'],
                   human_headroom_waiver=True, swe_officially_graded=8, imo=imo,
                   verified_ledger_member_sha256=index[LEDGER]['sha256'],
                   all_ledger_rows_sha256=ledger['all_ledger_rows_sha256'])
    paths = gates_for('2B-3')
    authorize_provider(WORK / 'paid_config.json', '2B-3', paths, {stage: sha(path) for stage, path in paths.items()})
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    acceptance['gates']['2B-2'] = receipt
    acceptance['substage_status'].update({'2B-2': PASS, '2B-3': 'not_started'})
    write(PUBLIC / 'phase2b_acceptance.json', acceptance)
    print('Clean IMO 10/10 calibration passed. Verified exact ledger chain admits 2B-3.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('zero', 'calibration'))
    {'zero': zero, 'calibration': calibration}[parser.parse_args().action]()
