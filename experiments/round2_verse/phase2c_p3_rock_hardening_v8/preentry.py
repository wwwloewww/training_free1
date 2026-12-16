"""Allow one fresh submission only after the evidenced scheduler pip failure."""
import json
from hashlib import sha256

import oss2

from .history import RUN, WORK, read, write, sha
from .control import control, gate, direct_store, PREFIX_RUN

FIRST = WORK / 'p3-hardening-v8'
RETRY = WORK / 'p3-hardening-v8-retry1'
TASK = '01a27f7bc3eac8950a71d0f3424388ec'


def checked(*args):
    cp = control.cli(['nebula-cli', 'task', *args])
    cp.check_returncode()
    return cp.stdout


def verify_absence(directory):
    plan = read(directory / 'plan.json')
    assert read(directory / 'task.json')['task_id'] == TASK
    assert read(directory / 'platform-check.json')['status'] == 'FAILED'
    assert read(directory / 'credential_cleanup.json')['encrypted_objects_remaining'] == 0
    assert not any((directory / f).exists() for f in
                   ('handoff.intent', 'credential_handoff.json', 'latest-status.json'))
    assert not list(oss2.ObjectIterator(direct_store(), prefix=plan['prefix']))
    return plan


def qualify():
    assert RUN == FIRST and not RETRY.exists()
    plan = verify_absence(FIRST)
    gate(RUN, plan)
    assert plan['prefix'] == PREFIX_RUN
    rows = json.loads(checked('list', '--job_name', 'trainingfree1-' + FIRST.name,
                              '--nebula_project', 'nebula_trial', '--output', 'json', '--silent'))
    row, = rows
    assert row['task_id'] == TASK and row['status'].upper() == 'FAILED'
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
    err = logs['scheduler-0_stderr']
    error = 'ERROR: No matching distribution found for pip==24.0'
    assert err.index('python -m pip install --upgrade pip==24.0') < err.index(error)
    assert 'Successfully installed pip-24.0' in logs['worker-0_stdout']
    assert 'InstallPy3Deps' in logs['worker-0_stderr']
    proof = dict(task_id=TASK, job_name=row['job_name'], status='FAILED', seconds=row['duration'],
                 rounds=1, max_failover_times=0, scheduler_exit=1, scheduler_error=error,
                 worker_container_exit=143, worker_pip_installed=True, worker_entry=False,
                 model_calls=0, tokens=0, rock_attempts=0, handoff=False, oss_prefix_empty=True,
                 logs_sha256={k: sha256(v.encode()).hexdigest() for k, v in logs.items()},
                 records_sha256={n: sha(FIRST / n) for n in (
                     'unit.json', 'unit.log', 'task.json', 'platform-check.json', 'submit.intent.json',
                     'submission.log', 'credential_cleanup.json', 'bundle/source-manifest.json')})
    from .deliver import public_value
    public_value(proof)
    write(FIRST / 'preentry.json', proof)
    RETRY.mkdir(mode=0o700)
    FIRST.rename(RETRY / 'attempt-0')
    print(TASK, error, 'verified pre-entry, no handoff, no ROCK or model use')


def check_retry(plan):
    assert RUN == RETRY and not FIRST.exists()
    directory = RETRY / 'attempt-0'
    original = verify_absence(directory)
    proof = read(directory / 'preentry.json')
    assert proof['task_id'] == TASK and proof['worker_entry'] is proof['handoff'] is False
    assert proof['tokens'] == proof['rock_attempts'] == proof['model_calls'] == 0
    assert all(sha(directory / n) == h for n, h in proof['records_sha256'].items())
    assert plan['source_manifest'] == original['source_manifest']
    assert set(plan['nonces'].values()).isdisjoint(original['nonces'].values())
    assert plan['prefix'] == PREFIX_RUN != original['prefix']
    return proof


if __name__ == '__main__':
    qualify()
