"""Verify this continuation's terminal evidence and publish aggregate receipts."""
import argparse
import json
from pathlib import Path
import sys
import time

from ..phase2b_rev8_resume import finalize_stage
from ..phase2b_rev8_resume.approved_policy_candidate.gate_policy import SUBCAPS
from .control import TERMINAL
from .prepare_gate import PUBLIC, RUN, WORK, read, sha, write
from .prepare_stage import latest_calibration


def verified_run(run):
    status = read(run / 'latest-status.json')
    proof = read(run / 'cli_verified_receipt.json')
    task = read(run / 'task.json')
    platform = read(run / 'platform-check.json')
    assert platform['task_id'] == task['task_id'] and platform['status'] in TERMINAL
    assert status['terminal'] and proof['sha256'] == status['artifact']['sha256']
    assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    index = read(run / 'verified_archive_member_sha256.json')
    manifest = read(run / 'plan.json')['source_manifest']['files']
    if status.get('prior_model_calls') or status['exit_code'] == 0:
        for name, digest in manifest.items():
            assert index['output/reviewed-source-snapshot/' + name]['sha256'] == digest
    return status, proof, index


def stop(stage, status, proof):
    target = PUBLIC / 'phase2b_acceptance.json'
    if target.exists():
        acceptance = read(target)
    else:
        acceptance = {'status': 'in_progress', 'model_API_key_read': False,
                      'substage_status': {f'2B-{i}': 'not_started' for i in range(4)}}
    steps = acceptance['substage_status']
    steps[stage] = 'failed'
    for later in sorted(steps):
        if later > stage:
            steps[later] = 'not_run_failed_prior_gate'
    failure = {'status': 'failed', 'failed_gate': stage, 'error_type': status.get('error_type'),
               'reason': status.get('error_message', 'Mandatory worker acceptance failed'),
               'worker_archive_sha256': proof['sha256'], 'new_model_calls': status.get('rev8_model_api_calls', 0),
               'no_automatic_retry': True, 'checked_unix': time.time()}
    write(WORK / 'STOP_LOSS.json', failure)
    acceptance.update(status='failed', stop_loss=failure)
    write(target, acceptance)
    print(json.dumps({'stage': stage, 'status': 'failed', 'archive_sha256': proof['sha256']}))


def member(run, index, name):
    file = run / 'verified_metadata' / name
    entry = index['output/' + name]
    assert sha(file) == entry['sha256'] and file.stat().st_size == entry['bytes']
    return read(file)


def check_ledger(run, stage, index):
    events = member(run, index, 'ledger_export.json')['events']
    prior = events[:1235]
    assert len(prior) == 1235 and sum(row['used'] or 0 for row in prior) == 5840709
    assert sum(row['reserved'] for row in prior if row['state'] in ('unknown', 'pending')) == 300000
    proof = member(run, index, 'historical_ledger_rows_unchanged.json')
    assert proof['historical_rows_unchanged']
    carry = member(run, index, 'ledger_carry_receipt.json')
    current_plan = read(run / 'plan.json')
    assert carry['budget_reset'] is False
    assert carry['source_archive_sha256'] == current_plan['prior_ledger_archive_sha256']
    assert carry['ledger_member_sha256'] == current_plan['prior_ledger_member_sha256']
    if stage == '2B-2':
        assert carry['prior_calls'] == proof['prior_rows'] == 1235
        assert proof['historical_rows_sha256'] == 'c5acb0cb4596c9f0e3663695938dccb9d365da2d709e8caa2e543921c086453b'
    else:
        calibration = latest_calibration()
        _, source, previous_index = verified_run(calibration)
        assert source['sha256'] == carry['source_archive_sha256']
        assert previous_index['output/production-ledger.sqlite']['sha256'] == carry['ledger_member_sha256']
        previous = calibration / 'verified_metadata/ledger_export.json'
        assert sha(previous) == previous_index['output/ledger_export.json']['sha256']
        previous_events = read(previous)['events']
        assert carry['prior_calls'] == proof['prior_rows'] == len(previous_events)
        assert events[:len(previous_events)] == previous_events
    return events


def calibration_scope(run, index, events):
    bundle = run / 'bundle'
    expected_swe = read(bundle / 'swe_slice_plan.json')['validation10_case_ids']
    expected_imo = read(bundle / 'imo_calibration_plan.json')['opaque_validation10_ids']
    rows = member(run, index, 'episode_telemetry.private.json')
    groups = {domain: [row for row in rows if row['domain'] == domain]
              for domain in ('swe', 'imo_grading')}
    fresh = events[1235:]
    jobs = {row['episode_id']: [] for row in rows}
    for event in fresh:
        if event.get('episode_id') in jobs:
            jobs[event['episode_id']].append(event)
    identities = member(run, index, 'actual_role_lifetimes.private.json')
    summary = member(run, index, 'stage_program_summary.private.json')
    checks = {
        'frozen_swe_order': [row['task_id'] for row in groups['swe']] == expected_swe,
        'frozen_imo_order': [row['task_id'] for row in groups['imo_grading']] == expected_imo,
        'twenty_distinct_episode_ledgers': len(rows) == len(jobs) == 20 and
            sum(map(len, jobs.values())) == len(fresh) and all(jobs.values()),
        'all_new_requests_attributed_to_calibration_executors': all(
            event['stage'] == '2B-2' and event['role'] == 'executor' and event['state'] == 'settled'
            for event in fresh),
        'row_usage_matches_ledger': all(
            row['calls'] == len(jobs[row['episode_id']]) and row['confirmed_tokens'] ==
            sum(event['used'] for event in jobs[row['episode_id']]) for row in rows),
        'fresh_s0_for_all_roles': len(identities) == 20 and all(
            row['role'] == 'executor' and row['fresh_s0_verified_before_candidate']
            and row['status'] == 'completed' for row in identities),
        'both_domains_started_from_the_frozen_s0': summary['s0_tree_sha256'] ==
            read(bundle / 'frozen-s0-manifest.json')['tree_sha256'],
    }
    write(PUBLIC / 'calibration_scope_verification.json', {'checks': checks, 'passed': all(checks.values()),
          'swe_frozen_plan_sha256': sha(bundle / 'swe_slice_plan.json'),
          'imo_frozen_plan_sha256': sha(bundle / 'imo_calibration_plan.json'),
          'new_request_count': len(fresh)})
    return checks


def record_calibration_budget_stop(run, index, events, proof):
    receipt = read(run / 'actor_failure_metadata.json')
    assert receipt['worker_archive_sha256'] == proof['sha256']
    denied = [row for row in receipt['failures'] if row['local_role_broker_HTTP_status'] == 402]
    if not denied:
        return
    for row in denied:
        assert index[row['source_member']]['sha256'] == row['source_member_sha256']
    episodes = member(run, index, 'episode_telemetry.private.json')
    swe = [row for row in episodes if row['domain'] == 'swe']
    imo = [row for row in episodes if row['domain'] == 'imo_grading']
    graded = [row for row in swe if row.get('grader_offline') is True and not row.get('error_type')]
    stage_events = [event for event in events if event['stage'] == '2B-2']
    charged = sum(event['used'] if event['state'] in ('settled', 'bound_violation') else event['reserved']
                  for event in stage_events)
    fresh = events[1235:]
    write(PUBLIC / 'calibration_budget_stop.json', {
        'status': 'stopped_by_local_budget_admission', 'worker_archive_sha256': proof['sha256'],
        'local_role_broker_HTTP_status': 402, 'actor_stop_evidence': denied,
        'new_calls': len(fresh), 'new_confirmed_tokens': sum(event['used'] or 0 for event in fresh),
        'new_unsettled_or_unknown': sum(event['state'] in ('pending', 'unknown') for event in fresh),
        'stage_2B2_cap': SUBCAPS['2B-2'], 'stage_2B2_charged': charged,
        'stage_2B2_unallocated_tokens': SUBCAPS['2B-2'] - charged,
        'last_admitted_call_reserved_tokens': stage_events[-1]['reserved'],
        'denied_call_exact_reservation_logged': False,
        'swe_attempted': len(swe), 'swe_officially_graded': len(graded),
        'swe_official_passes': sum(row['passed'] for row in graded),
        'swe_full_10_score': None,
        'imo_executed': sum(bool(row.get('completed')) and not row.get('error_type') for row in imo),
        'imo_official_score_emitted': 'output/s0_calibration_imo.private.json' in index,
    })


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    assert run.parent == WORK.resolve()
    plan = read(run / 'plan.json')
    stage = plan['stage']
    status, proof, index = verified_run(run)
    if stage == '2B-0':
        assert run == RUN and status['exit_code'] != 0
        assert status['model_api_calls'] == status['api_tokens'] == 0
        stop(stage, status, proof)
        return
    ledger_path = run / 'verified_metadata/ledger_export.json'
    if not ledger_path.exists():
        assert status['exit_code'] != 0 and status['model_api_calls'] == status['api_tokens'] == 0
        stop(stage, status, proof)
        return
    events = check_ledger(run, stage, index)
    assert read(run / 'credential-handoff-receipt.json')['encrypted_control_objects_deleted']
    platform = read(run / 'platform-check.json')['status']
    if status['exit_code'] == 0 and platform != 'SUCCESS':
        # An archived successful workload cannot unlock spending if its own
        # platform task failed. The accepted Rev7 recovery is historical only.
        reason = f'Worker exited 0, but Nebula ended with {platform}'
        stop(stage, {**status, 'error_type': 'PlatformTerminalMismatch', 'error_message': reason}, proof)
        return
    if stage == '2B-2' and status['exit_code'] == 0:
        checks = calibration_scope(run, index, events)
        if not all(checks.values()):
            reason = 'Calibration evidence mismatch: ' + ', '.join(name for name, passed in checks.items() if not passed)
            stop(stage, {**status, 'error_message': reason}, proof)
            return
    # The same storage-only reader and stage criteria apply to this run. Bind
    # its paths and independently approved cap without editing prior history.
    finalize_stage.WORK = WORK
    finalize_stage.PUBLIC = PUBLIC
    finalize_stage.SUBCAPS = SUBCAPS
    sys.argv = [sys.argv[0], '--run-dir', str(run)]
    finalize_stage.main()
    if stage == '2B-2' and status['exit_code'] != 0:
        record_calibration_budget_stop(run, index, events, proof)


if __name__ == '__main__':
    main()
