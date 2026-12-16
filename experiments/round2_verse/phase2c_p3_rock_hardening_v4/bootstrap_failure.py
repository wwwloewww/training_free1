"""Host-only audit for the single v4 pod that failed before worker.py.

The submitted collector and delivery code require a worker archive. Preserve those
exact bytes and keep diagnostic evidence distinct from missing worker output.
"""
import argparse
import gzip
import io
import json
import re
import tarfile

import oss2

from .collect import REPORTS, digest, metrics, roster
from .control import BUNDLE, PREFIX_RUN, RUN, control, direct_store, gate
from .deliver import CREDENTIAL, SECRET, SUFFIX, cleanup, full_read, members, public_check, public_value
from .history import PREFIX, PUBLIC, ROOT, WORK, read, sha, write
from .policy import AUTH, BASELINE, CLOSED, MODEL, NAME, TOTAL

TASK = '01a27ece03f9f5b3e20f3204435ab7c4'
JOB = 'trainingfree1-p3-hardening-v4'
DIAGNOSTICS = 'platform/bootstrap.tar.gz'
REPORT_NAMES = ('authorization.json', *REPORTS, 'token_summary.json', 'historical_integrity.json',
                'final_process_shutdown.json', 'cross_family_final_roster.json', 'bootstrap_failure.json')


def no_worker():
    plan = read(RUN / 'plan.json')
    gate(RUN, plan)
    assert read(RUN / 'task.json')['task_id'] == TASK and 'trainingfree1-' + RUN.name == JOB
    assert not any((RUN / name).exists() for name in
                   ('handoff.intent', 'credential_handoff.json', 'latest-status.json'))
    assert read(RUN / 'credential_cleanup.json')['encrypted_objects_remaining'] == 0
    store = direct_store()
    assert not list(oss2.ObjectIterator(store, prefix=PREFIX_RUN))
    assert not any(store.object_exists(key) for key in
                   [plan['status_key'], plan['results_key'], *plan['envelope_keys'].values()])
    return plan


def task_query(*args):
    cp = control.cli(['nebula-cli', 'task', *args])
    assert cp.returncode == 0
    return cp


def terminal_job():
    cp = task_query('list', '--job_name', JOB, '--nebula_project', 'nebula_trial',
                    '--output', 'json', '--silent')
    row, = json.loads(cp.stdout)
    assert row['job_name'] == JOB and row['task_id'] == TASK and row['status'].upper() == 'FAILED'
    return dict(task_id=TASK, job_name=JOB, status='FAILED', duration_seconds=row['duration'],
                matching_jobs=1, active_jobs=0)


def diagnostics():
    job = terminal_job()
    details = task_query('get', TASK).stdout
    assert '--max_failover_times=0' in details and 'exitCode is 1' in details
    job['task_get_sha256'] = digest(details.encode())
    streams = {}
    for stream in ('stderr', 'stdout'):
        cp = task_query('logs', TASK, '--tail', '400', '-t', stream)
        combined = cp.stdout + '\n' + cp.stderr
        assert 'round 1/1 (#0)' in combined and 'status=FAIL exit=1' in combined
        assert 'worker.py' not in cp.stdout
        streams[stream] = dict(sha256=digest(cp.stdout.encode()), size=len(cp.stdout.encode()),
                               tail_lines_requested=400)
        if stream == 'stderr':
            lines = [line for line in cp.stdout.splitlines() if 'pip==24.0' in line]
            assert len(lines) == 3 and lines[0].endswith('python -m pip install --upgrade pip==24.0')
            assert lines[1].endswith('pip==24.0 (from versions: none)')
            assert lines[2] == 'ERROR: No matching distribution found for pip==24.0'
            streams[stream]['excerpt'] = lines
    return dict(job=job, streams=streams, rounds=1, pod_exit=1, max_failover_times=0,
                run_prefix_empty=True, handoff_intent=False, worker_artifact=False)


def collect():
    plan = no_worker()
    platform, state = control.poll(RUN, plan, show=False)
    assert platform == 'FAILED' and state is None
    audit = diagnostics()
    write(RUN / 'platform_diagnostics.json', audit)
    reason = 'nebula_bootstrap_pip_install_failed'
    gate_row = dict(status='not_run', reason=reason, waves=[], rock_capacity=6, model_calls=0,
                    tokens=0, experiments=0, active_counts=[], remaining_active_instances=0)
    swe = dict(status='not_run_gate_not_passed', model=MODEL, backend='rock_sandbox', source_cases=[],
               official_denominator=3, calls=0, confirmed_tokens=0, tokens=0, wall_seconds=None, **metrics([]))
    tokens = dict(calls=0, confirmed_tokens=0, hard_limit=TOTAL, unknown_requests=0,
                  retained_reservations=0, confirmed_plus_retained_reservations=0, bound_violations=0,
                  max_in_flight_reservations=0, cache_hit_rate=None, stopped=False,
                  response_identity_mismatches=0, sqlite_integrity_checked=False,
                  basis='No worker entry or credential handoff')
    decisions = roster(swe, tokens, False)
    decisions['rock'] = dict(rock_capacity=6, disk='20g', gate='not_run', conclusion='not_admitted')
    shutdown = dict(task_id=TASK, nebula_status=platform, terminal=True, active_nebula_jobs=0,
                    pod_exit=1, worker_exit=None, engine_namespace_started=False,
                    rock_experiments=0, active_counts=[], remaining_rock_instances=0,
                    remaining_encrypted_objects=0, both_received=False, authorizations=CLOSED)
    reports = {REPORTS[0]: gate_row, REPORTS[1]: dict(attempts=[], total_attempts=0), REPORTS[2]: swe,
               'token_summary.json': tokens, 'cross_family_final_roster.json': decisions,
               'final_process_shutdown.json': shutdown,
               'bootstrap_failure.json': dict(reason=reason, worker_started=False, handoff_started=False,
                   worker_artifact=False, run_prefix_empty=True, rounds=1, max_failover_times=0,
                   error=audit['streams']['stderr']['excerpt'][-1], **audit['job'])}
    for name, row in reports.items():
        public_value(row)
        write(PUBLIC / name, row)
    print(reports['bootstrap_failure.json'])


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
    assert all(read(PUBLIC / 'bootstrap_failure.json')[k] == v for k, v in job.items())
    integrity = read(PUBLIC / 'historical_integrity.json')
    assert integrity['after_execution'] and integrity['status'] == 'passed' and integrity['baseline_commit'] == BASELINE
    shutdown = read(PUBLIC / 'final_process_shutdown.json')
    assert shutdown['terminal'] and shutdown['task_id'] == TASK and shutdown['worker_exit'] is None
    assert shutdown['remaining_rock_instances'] == shutdown['remaining_encrypted_objects'] == 0
    platform = {n: (RUN / n).read_bytes() for n in ('platform_diagnostics.json', 'platform-check.json', 'task.json')}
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
