"""Host-only collection for the two terminal pre-entry failures. No worker output exists."""
import argparse
import gzip
import io
import json
import tarfile

import oss2

from .collect import REPORTS, digest, metrics, roster
from .control import BUNDLE, PREFIX_RUN, RUN, control, direct_store, gate
from .deliver import CREDENTIAL, SECRET, SUFFIX, cleanup, full_read, members, public_check, public_value
from .history import PREFIX, PUBLIC, ROOT, WORK, read, sha, write
from .policy import AUTH, BASELINE, CLOSED, MODEL, NAME, TOTAL, V6_GATE, sealed_gate
from .preentry import checked, check_retry, RETRY

TASK = '01a27f8035cf95e72fb09966413dbf02'
JOB = 'trainingfree1-' + RETRY.name
DIAGNOSTICS = 'platform/bootstrap.tar.gz'
REPORT_NAMES = ('authorization.json', 'request_bound_calibration.json', *REPORTS,
                'token_summary.json', 'historical_integrity.json', 'final_process_shutdown.json',
                'cross_family_final_roster.json', 'bootstrap_failure.json')


def no_worker():
    assert RUN == RETRY and read(RUN / 'task.json')['task_id'] == TASK
    plan = read(RUN / 'plan.json')
    gate(RUN, plan)
    check_retry(plan)
    assert all(not (RUN / n).exists() for n in ('handoff.intent', 'credential_handoff.json', 'latest-status.json'))
    assert read(RUN / 'credential_cleanup.json')['encrypted_objects_remaining'] == 0
    store = direct_store()
    assert not list(oss2.ObjectIterator(store, prefix=PREFIX_RUN))
    assert not any(store.object_exists(key) for key in
                   [plan['status_key'], plan['results_key'], *plan['envelope_keys'].values()])
    return plan


def terminal_job():
    row, = json.loads(checked('list', '--job_name', JOB, '--nebula_project', 'nebula_trial',
                              '--output', 'json', '--silent'))
    assert row['job_name'] == JOB and row['task_id'] == TASK and row['status'].upper() == 'FAILED'
    return dict(task_id=TASK, job_name=JOB, status='FAILED', seconds=row['duration'])


def diagnostics():
    details = checked('get', TASK)
    assert '--max_failover_times=0' in details and 'scheduler-0 failed' in details and 'exitCode is 1' in details
    rounds = checked('rounds', TASK)
    assert 'Total Rounds  1' in rounds and '143 (SIGTERM' in rounds
    logs = {}
    for role in ('worker-0', 'scheduler-0'):
        for stream in ('stderr', 'stdout'):
            data = checked('logs', TASK, '--container_id', role, '--tail', '1000', '-t', stream)
            assert 0 < len(data.encode()) < 1000 * 1024 and 'worker.py' not in data
            logs[role + '_' + stream] = data
    error = 'ERROR: No matching distribution found for tornado==6.1'
    assert error in logs['scheduler-0_stderr']
    assert 'Collecting tornado==6.1' in logs['worker-0_stdout']
    assert 'InstallPy3Deps' in logs['worker-0_stderr']
    return dict(**terminal_job(), rounds=1, max_failover_times=0, scheduler_exit=1,
                scheduler_error=error, worker_container_exit=143, worker_entry=False,
                handoff=False, oss_prefix_empty=True, model_calls=0, tokens=0, rock_attempts=0,
                logs_sha256={k: digest(v.encode()) for k, v in logs.items()},
                task_get_sha256=digest(details.encode()), rounds_sha256=digest(rounds.encode()))


def collect():
    plan = no_worker()
    platform, state = control.poll(RUN, plan, show=False)
    assert platform == 'FAILED' and state is None
    audit = diagnostics()
    write(RUN / 'platform_diagnostics.json', audit)
    gate_file = BUNDLE / 'prior' / REPORTS[0]
    gate_row = sealed_gate(gate_file)
    rows = [dict(index=i, scored=False, passed=None, normally_completed=None, calls=0,
                 tokens=0, elapsed_seconds=None, step='not_started', pytest_counts=None,
                 grader_log_sha256=None) for i in range(3)]
    swe = dict(status='not_started', model=MODEL, backend='rock_sandbox', source_cases=rows,
               official_denominator=3, scored_cases=0, calls=0, confirmed_tokens=0,
               tokens=0, wall_seconds=None, **metrics(rows))
    tokens = dict(calls=0, confirmed_tokens=0, hard_limit=TOTAL, unknown_requests=0,
                  retained_reservations=0, confirmed_plus_retained_reservations=0, bound_violations=0,
                  max_in_flight_reservations=0, cache_hit_rate=None, stopped=False,
                  response_identity_mismatches=0, sqlite_integrity_checked=False,
                  basis='No worker entry or credential handoff in either attempt')
    decisions = roster(swe, tokens, False)
    decisions['rock'] = dict(gate_source='sealed_v6', gate_sha256=V6_GATE, rock_capacity=6,
                             disk=AUTH['rock_spec']['disk'], gate=gate_row['status'], conclusion='passed')
    shutdown = dict(task_id=TASK, nebula_status=platform, terminal=True, active_nebula_jobs=0,
                    worker_exit=None, worker_started=False, engine_namespace_started=False,
                    rock_experiments=0, active_counts=[], remaining_rock_instances=0,
                    remaining_encrypted_objects=0, both_received=False, authorizations=CLOSED)
    reports = {REPORTS[1]: dict(attempts=[], total_attempts=0), REPORTS[2]: swe,
               'token_summary.json': tokens, 'cross_family_final_roster.json': decisions,
               'final_process_shutdown.json': shutdown,
               'bootstrap_failure.json': dict(first_attempt=check_retry(plan), retry=audit,
                                              preentry_retries=1, step2_attempts=0)}
    (PUBLIC / REPORTS[0]).write_bytes(gate_file.read_bytes())
    for name, row in reports.items():
        public_value(row)
        write(PUBLIC / name, row)
    print(TASK, audit['scheduler_error'], 'Step 2 not started')


def pack(entries):
    index = {name: dict(sha256=digest(data), bytes=len(data)) for name, data in entries.items()}
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as t:
        for name, data in sorted({**entries, 'MEMBER_SHA256.json': json.dumps(index, sort_keys=True).encode()}.items()):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    payload = gzip.compress(stream.getvalue(), mtime=0)
    proof = dict(kind=NAME, layout='delivery', bytes=len(payload), sha256=digest(payload), members=len(index))
    assert members(payload, proof) == len(index)
    return payload, proof


def deliver():
    plan = no_worker()
    job = terminal_job()
    assert all(read(PUBLIC / 'bootstrap_failure.json')['retry'][k] == v for k, v in job.items())
    integrity = read(PUBLIC / 'historical_integrity.json')
    assert integrity['after_execution'] and integrity['status'] == 'passed' and integrity['baseline_commit'] == BASELINE
    shutdown = read(PUBLIC / 'final_process_shutdown.json')
    assert shutdown['terminal'] and shutdown['task_id'] == TASK and shutdown['worker_exit'] is None
    assert shutdown['remaining_rock_instances'] == shutdown['remaining_encrypted_objects'] == 0
    platform = {n: (RUN / n).read_bytes() for n in ('platform_diagnostics.json', 'platform-check.json', 'task.json')}
    first = RUN / 'attempt-0'
    for name in ('preentry.json', 'task.json', 'platform-check.json', 'credential_cleanup.json',
                 'unit.json', 'unit.log', 'submit.intent.json', 'submission.log'):
        platform['attempt-0/' + name] = (first / name).read_bytes()
    platform['attempt-0/resource_checks.json'] = json.dumps([
        dict(command=r['command'], unix=r['unix'], sha256=digest(r['output'].encode()))
        for r in read(first / 'resource-query.private.json')]).encode()
    for directory in (first, RUN):
        unit = read(directory / 'unit.json')
        assert unit['passed'] and unit['model_calls'] == 0
        assert unit['log_sha256'] == sha(directory / 'unit.log')
        assert unit['manifest_sha256'] == sha(BUNDLE / 'source-manifest.json')
        assert unit['tests'] == read(RUN / 'unit.json')['tests']
    for data in platform.values():
        assert not CREDENTIAL.search(data) and not SECRET.search(data)
    nested, inner = pack(platform)
    entries = {DIAGNOSTICS: nested, 'audit/baseline.private.json': (WORK / 'baseline.private.json').read_bytes()}
    for name in ('unit.log', 'unit.json', 'submit.intent.json', 'submission.log', 'credential_cleanup.json'):
        data = (RUN / name).read_bytes()
        assert not CREDENTIAL.search(data) and not SECRET.search(data)
        entries['controller/' + name] = data
    checks = [dict(command=r['command'], unix=r['unix'], sha256=digest(r['output'].encode()))
              for r in read(RUN / 'resource-query.private.json')]
    entries['controller/resource_checks.json'] = json.dumps(checks).encode()
    for name in REPORT_NAMES:
        public_check(PUBLIC / name)
        entries['light_results/' + name] = (PUBLIC / name).read_bytes()
    for path in (ROOT / 'experiments/round2_verse' / NAME).glob('*.py'):
        entries['controller/code/' + path.name] = path.read_bytes()
    entries['submitted/source-manifest.json'] = (BUNDLE / 'source-manifest.json').read_bytes()
    for name, expected in plan['source_manifest']['files'].items():
        assert sha(BUNDLE / name) == expected and not name.startswith('private-')
        entries['submitted/' + name] = (BUNDLE / name).read_bytes()
    payload, row = pack(entries)
    row['key'] = PREFIX + SUFFIX
    store = direct_store()
    if not store.object_exists(row['key']):
        store.put_object(row['key'], payload, headers={'x-oss-forbid-overwrite': 'true'})
    verified, body = full_read(row, True)
    assert verified == row['sha256'] and body == payload and members(body, row) == row['members']
    with tarfile.open(fileobj=io.BytesIO(body)) as t:
        check = t.extractfile(DIAGNOSTICS).read()
    assert digest(check) == inner['sha256'] and members(check, inner) == inner['members']
    receipt = dict(object_suffix=SUFFIX, sha256=verified, bytes=len(body), members=row['members'],
                   worker_sha256=None, worker_members=None, nested_worker_members_verified=None,
                   worker_artifact_status='absent_before_entry', nested_platform_members_verified=True,
                   platform_sha256=inner['sha256'], platform_members=inner['members'],
                   oss_cli_full_readback_verified=True, all_member_sha256_verified=True,
                   offline_tests_passed=read(RUN / 'unit.json')['tests'])
    write(PUBLIC / 'delivery_archive.json', receipt)
    cleanup(receipt)
    print(receipt)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['collect', 'deliver'])
    args = parser.parse_args()
    {'collect': collect, 'deliver': deliver}[args.action]()
