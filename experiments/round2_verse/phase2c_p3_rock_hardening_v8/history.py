"""Validate the accepted Git tree, immutable OSS inventory and all P0 and paid deliveries."""
import io
import subprocess
import tarfile
import json
from hashlib import sha256
from infra.oss import BUCKET, PREFIX
from ..phase2c_probes import history as old
from ..phase2c_0.common import read, write, sha, ROOT, REV12_WORK
from .policy import BASELINE, DELIVERY, PAID_DELIVERY, NAME, FROZEN, AUTH, verify, V1_NAME, V1_DELIVERY, V2_NAME, V2_DELIVERY, V3_NAME, V3_DELIVERY, V4_NAME, V4_DELIVERY, V5_NAME, V5_DELIVERY, V6_NAME, V6_DELIVERY, V6_GATE, V7_NAME, V7_DELIVERY, BOUNDS_SHA

WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
RUN = WORK / 'p3-hardening-v8'
if (WORK / 'p3-hardening-v8-retry1/attempt-0/preentry.json').is_file():
    RUN = WORK / 'p3-hardening-v8-retry1'
P0 = old.PUBLIC / 'p0_acceptance.json'
AUTH_PATH = PUBLIC / 'authorization.json'
PRIOR_DIR = PUBLIC.parent / 'phase2c_probes_paid'
OWN = f'oss://{BUCKET}/{PREFIX}round2_verse/{NAME}/'
MEMOS = {
    'PROJECT_HANDOFF.md': '06265610d1052408c1c1d06adf257fb1aafebd59224d59f7bc2cf7d1c0ef8882',
    'long_text_9cfcfb0c-a0da-4941-85b5-f71e3315a3f1.txt': '919b7686e1250a4e6b0af2dfa936b28b964c7f8dd94c7288d64d265f118beae2',
}


def check_scope(git):
    scoped = ('experiments/round2_verse/' + NAME + '/', 'results/round2_verse/' + NAME + '/')
    untracked = set(git('ls-files', '-z', '--others', '--exclude-standard').decode().split('\0'))
    for name, digest in MEMOS.items():
        memo = ROOT / name
        if name in untracked and memo.is_file() and not memo.is_symlink() and sha(memo) == digest:
            untracked.remove(name)
        else:
            raise PermissionError('Missing or modified untracked memo')
    paths = untracked
    for flags in ((), ('--cached',)):
        changed = git('diff', *flags, '--name-only', '--no-renames', '-z', BASELINE)
        paths.update(changed.decode().split('\0'))
    for path in paths:
        if path and path != 'LOG.md' and not path.startswith(scoped):
            raise PermissionError('Outside stage scope: ' + path)


def terminal_sandboxes(report):
    """Bind each post-run CLI status to the verified worker experiment and sandbox."""
    import os
    from concurrent.futures import ThreadPoolExecutor
    from .collect import EXPERIMENT
    proof = read(RUN / 'cli_verified_receipt.json')
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == read(PUBLIC / 'final_process_shutdown.json')['verified_worker_sha256']
    assert old.history_layered.members(raw, proof) == proof['members']
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        sandbox = json.load(archive.extractfile('output/sandbox.private.json'))
        # The coordinator wraps actor stops in RuntimeError. Preserve the
        # narrower error classification without publishing identity or inputs.
        stops = []
        for row in read(PUBLIC / 'cell3a_swe_minimax_source3.json')['source_cases']:
            if row['step'] != 'solver' or row['scored']:
                continue
            i = row['index']
            member = f'output/s-{i}/actors/{1000*i+1:04d}-executor/output/actor_result.json'
            if member not in archive.getnames():
                continue
            data = archive.extractfile(member).read()
            actor = json.loads(data)
            if actor['status'] == 'stopped':
                stops.append(dict(index=i, error_type=actor['error_type'],
                                  local_broker_http_status=actor.get('broker_HTTP_status'),
                                  actor_result_sha256=sha256(data).hexdigest()))
        report['solver_actor_stops'] = stops
    attempts = read(PUBLIC / 'rock_startup_telemetry.json')['attempts']
    assert sorted(a['experiment'] for a in attempts) == sorted(sandbox['all_experiments'])
    key = subprocess.check_output(['/usr/bin/security', 'find-generic-password', '-s', 'rock-my_project',
                                   '-a', os.environ['USER'], '-w'], text=True, timeout=20).strip()
    env = {**os.environ, 'NO_PROXY': '.alibaba-inc.com', 'no_proxy': '.alibaba-inc.com', 'ROCK_API_KEY': key}

    def terminal(attempt):
        exp = attempt['experiment']
        assert EXPERIMENT.fullmatch(exp)
        sid = sandbox['created'][exp]
        result = subprocess.run(['rockcli', 'sandbox', sid, 'status', '-o', 'json'], env=env,
                                capture_output=True, timeout=60, check=True)
        data = json.loads(result.stdout)
        assert data['sandboxId'] == sid and data['namespace'] == 'my_project' and data['experimentId'] == exp
        assert data['state'] in ('deleted', 'stopped', 'expired', 'failed') and data['isAlive'] is False
        return dict(slot=attempt['slot'], stage=attempt['stage'], attempt=attempt['attempt'],
                    state=data['state'], alive=False, status_sha256=sha256(result.stdout).hexdigest())

    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(terminal, attempts))


def terminal_audit():
    from .control import control
    shutdown = read(PUBLIC / 'final_process_shutdown.json')
    from .preentry import check_retry, FIRST
    before = check_retry(read(RUN / 'plan.json'))
    name = 'trainingfree1-' + RUN.name
    cp = control.cli(['nebula-cli', 'task', 'list', '--job_name', 'trainingfree1-' + FIRST.name, '--nebula_project',
                      'nebula_trial', '--output', 'json', '--silent'])
    cp.check_returncode()
    rows = json.loads(cp.stdout)
    if not any(r['job_name'] == name for r in rows):
        from .preentry import checked
        rows.extend(json.loads(checked('list', '--job_name', name, '--nebula_project',
                                       'nebula_trial', '--output', 'json', '--silent')))
    assert len(rows) == 2 and all(r['status'].upper() in control.TERMINAL for r in rows)
    first, = [r for r in rows if r['task_id'] == before['task_id']]
    assert first['status'].upper() == 'FAILED' and first['job_name'] == before['job_name']
    row, = [r for r in rows if r['job_name'] == name]
    assert row['job_name'] == name and row['task_id'] == shutdown['task_id'] == read(RUN / 'task.json')['task_id']
    assert row['status'].upper() == shutdown['nebula_status'] and shutdown['nebula_status'] in control.TERMINAL
    details = control.cli(['nebula-cli', 'task', 'get', row['task_id']])
    details.check_returncode()
    assert all(flag in details.stdout for flag in ('--algo_name=pytorch260', '--max_failover_times=0',
                                                    '--entry=worker.py'))
    assert read(RUN / 'credential_cleanup.json')['encrypted_objects_remaining'] == 0
    if shutdown['worker_exit'] is None:
        from .bootstrap_failure import no_worker
        no_worker()
        assert row['status'].upper() == 'FAILED' and shutdown['both_received'] is False
        envelopes = 0
    else:
        envelopes = len(set(read(RUN / 'credential_handoff.json')['envelope_sha256'].values()))
        assert envelopes == 2
    return dict(matching_jobs=2, active_jobs=0, preentry_retries=1, step2_retries=0,
                first_attempt=before, identical_source_manifest=True, max_failover_times=0,
                algo='pytorch260', nebula_seconds=row['duration'], distinct_envelopes=envelopes)


def check(final=False):
    def git(*args):
        return subprocess.check_output(['git', *args], cwd=ROOT)

    assert git('rev-parse', 'HEAD').decode().strip() == BASELINE
    check_scope(git)
    log = ROOT / 'LOG.md'
    original = git('show', BASELINE + ':LOG.md')
    assert not log.is_symlink() and log.read_bytes().startswith(original)
    assert git('show', ':LOG.md').startswith(original)
    assert not git('diff', '--summary', BASELINE, '--', 'LOG.md')
    names = git('ls-tree', '-r', '-z', '--name-only', BASELINE).decode().split('\0')
    inventory = {n: sha(ROOT / n) for n in names if n and n != 'LOG.md'}
    if not final:
        assert not (RUN / 'submit.intent.json').exists()
        WORK.mkdir(mode=0o700, parents=True, exist_ok=True)
        PUBLIC.mkdir(parents=True, exist_ok=True)
        if not AUTH_PATH.exists():
            write(AUTH_PATH, AUTH)
    verify(P0, AUTH_PATH)
    assert sha(P0.parent / 'native_request_bounds.json') == BOUNDS_SHA
    current = old.prior.listing()
    if not final:
        assert not any(k.startswith(OWN) for k in current)
    current = {k:v for k,v in current.items() if not k.startswith(OWN)}
    anchor = WORK/'baseline.private.json'
    data = dict(git=inventory, oss=current)
    if not anchor.exists() and not final:
        write(anchor,data)
    assert read(anchor) == json.loads(json.dumps(data))
    checked = []
    for folder in ('p0_initial','p0_repair','p0_revalidation',''):
        row = read(old.PUBLIC/folder/'delivery_archive.json')
        assert row['object_suffix'].startswith('round2_verse/phase2c_probes/')
        record = {**row, 'kind':NAME,'layout':'delivery','key':PREFIX+row['object_suffix']}
        digest, raw = old.history_layered.full_read(record,True)
        assert digest == row['sha256'] and old.history_layered.members(raw,record) == row['members']
        checked.append(dict(sha256=digest,members=row['members']))
        if folder=='p0_initial':
            with tarfile.open(fileobj=io.BytesIO(raw)) as t:
                prior = json.load(t.extractfile('private/historical_oss_metadata.private.json'))
            assert all(current[k]==v for k,v in prior.items())
    assert checked[-1]['sha256']==DELIVERY
    paid = read(PRIOR_DIR / 'delivery_archive.json')
    assert paid['object_suffix'] == 'round2_verse/phase2c_probes_paid/delivery/evidence.tar.gz'
    proof = dict(paid, kind=NAME, layout='delivery', key=PREFIX + paid['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == PAID_DELIVERY and old.history_layered.members(raw, proof) == 330
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        before = json.load(t.extractfile('audit/baseline.private.json'))['oss']
    paid_prefix = OWN.replace(NAME, 'phase2c_probes_paid')
    v1 = read(PUBLIC.parent / V1_NAME / 'delivery_archive.json')
    proof = dict(v1, kind=NAME, layout='delivery', key=PREFIX + v1['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V1_DELIVERY and old.history_layered.members(raw, proof) == 329
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v1 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
    v1_prefix = OWN.replace(NAME, V1_NAME)
    # v2 through v5 used stellarmesh-51 in slot 11. Retain the exact historical check.
    prior_gate = AUTH['gate_cases'][:11] + [AUTH['micro_validation3_case_ids'][0]]
    assert AUTH['gate_cases'][11] == AUTH['micro_validation3_case_ids'][2]
    v2 = read(PUBLIC.parent / V2_NAME / 'delivery_archive.json')
    proof = dict(v2, kind=NAME, layout='delivery', key=PREFIX + v2['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V2_DELIVERY and old.history_layered.members(raw, proof) == 330
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v2 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        prior_auth = json.load(t.extractfile('light_results/authorization.json'))
        assert prior_auth['gate_cases'] == prior_gate
        assert prior_auth['micro_validation3_case_ids'] == AUTH['micro_validation3_case_ids']
        assert prior_auth['authorizations'] == AUTH['authorizations']
    v2_prefix = OWN.replace(NAME, V2_NAME)
    v3 = read(PUBLIC.parent / V3_NAME / 'delivery_archive.json')
    proof = dict(v3, kind=NAME, layout='delivery', key=PREFIX + v3['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V3_DELIVERY and old.history_layered.members(raw, proof) == 331
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v3 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        prior_auth = json.load(t.extractfile('light_results/authorization.json'))
        assert prior_auth['gate_cases'] == prior_gate
        for field in ('micro_validation3_case_ids', 'authorizations', 'rock_spec', 'head_policy'):
            assert prior_auth[field] == AUTH[field]
    v3_prefix = OWN.replace(NAME, V3_NAME)
    v4 = read(PUBLIC.parent / V4_NAME / 'delivery_archive.json')
    proof = dict(v4, kind=NAME, layout='delivery', key=PREFIX + v4['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V4_DELIVERY and old.history_layered.members(raw, proof) == 330
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v4 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth['gate_cases'] == prior_gate
        for field in ('micro_validation3_case_ids', 'authorizations', 'rock_spec', 'head_policy',
                      'rock_gate_capacity', 'rock_waves', 'cleanup_seconds'):
            assert auth[field] == AUTH[field]
        assert auth['rock_max_start_attempts'] == 3
        assert auth['rock_start_timeout_seconds'] == 360 and AUTH['rock_start_timeout_seconds'] == 420
        platform = t.extractfile('platform/bootstrap.tar.gz').read()
        assert sha256(platform).hexdigest() == v4['platform_sha256']
        assert old.history_layered.members(platform, dict(proof, members=v4['platform_members'])) == 3
        submitted = [n for n in t.getnames() if n.startswith('submitted/')]
        assert len(submitted) == 298 and 'submitted/requirements.txt' not in submitted
        assert all(b'pip==24.0' not in t.extractfile(n).read() for n in submitted)
    v4_prefix = OWN.replace(NAME, V4_NAME)
    v5 = read(PUBLIC.parent / V5_NAME / 'delivery_archive.json')
    proof = dict(v5, kind=NAME, layout='delivery', key=PREFIX + v5['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V5_DELIVERY and old.history_layered.members(raw, proof) == 333
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v5 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth['rock_max_start_attempts'] == 3 and auth['min_start_interval'] == 6
        assert auth == read(PUBLIC.parent / V5_NAME / 'authorization.json')
        assert auth['gate_cases'] == prior_gate
        for field in ('micro_validation3_case_ids', 'authorizations', 'rock_spec', 'head_policy',
                      'rock_gate_capacity', 'rock_waves', 'cleanup_seconds',
                      'rock_start_timeout_seconds', 'max_total_tokens', 'reservation_floor'):
            assert auth[field] == AUTH[field]
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v5['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=v5['worker_members'])) == 24
    v5_prefix = OWN.replace(NAME, V5_NAME)
    v6 = read(PUBLIC.parent / V6_NAME / 'delivery_archive.json')
    proof = dict(v6, kind=NAME, layout='delivery', key=PREFIX + v6['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V6_DELIVERY and old.history_layered.members(raw, proof) == 334
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v6 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth == read(PUBLIC.parent / V6_NAME / 'authorization.json')
        assert auth['rock_max_start_attempts'] == 3 and auth['min_start_interval'] == 6
        for field in ('gate_cases', 'micro_validation3_case_ids', 'rock_spec', 'head_policy', 'authorizations',
                      'rock_gate_capacity', 'rock_waves', 'cleanup_seconds', 'rock_start_timeout_seconds',
                      'max_total_tokens', 'reservation_floor', 'api_concurrency_cap', 'swe_source3_capacity'):
            assert auth[field] == AUTH[field]
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v6['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=v6['worker_members'])) == 232
    with tarfile.open(fileobj=io.BytesIO(nested)) as t:
        assert sha256(t.extractfile('output/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
    from .calibrate import compute, RECEIPT
    from .provider import request_bound
    v7 = read(PUBLIC.parent / V7_NAME / 'delivery_archive.json')
    proof = dict(v7, kind=NAME, layout='delivery', key=PREFIX + v7['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V7_DELIVERY and old.history_layered.members(raw, proof) == 336
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v7 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth == read(PUBLIC.parent / V7_NAME / 'authorization.json')
        for field in auth.keys() - {'stage', 'ledger', 'baseline_commit'}:
            assert auth[field] == AUTH[field], field
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v7['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=v7['worker_members'])) == 393
    with tarfile.open(fileobj=io.BytesIO(nested)) as t:
        assert compute(t, request_bound) == read(RECEIPT)
    v7_prefix = OWN.replace(NAME, V7_NAME)
    v6_prefix = OWN.replace(NAME, V6_NAME)
    assert pre_v7 == {k: v for k, v in current.items() if not k.startswith(v7_prefix)}
    assert pre_v6 == {k: v for k, v in pre_v7.items() if not k.startswith(v6_prefix)}
    assert pre_v5 == {k: v for k, v in pre_v6.items() if not k.startswith(v5_prefix)}
    assert pre_v4 == {k: v for k, v in pre_v5.items() if not k.startswith(v4_prefix)}
    assert pre_v3 == {k: v for k, v in pre_v4.items() if not k.startswith(v3_prefix)}
    assert pre_v2 == {k: v for k, v in pre_v3.items() if not k.startswith(v2_prefix)}
    assert pre_v1 == {k: v for k, v in pre_v2.items() if not k.startswith(v1_prefix)}
    assert before == {k: v for k, v in pre_v1.items() if not k.startswith(paid_prefix)}
    for path,digest in FROZEN.items():
        if path.startswith('phase2b_rev8_resume/'):
            assert sha(ROOT / 'experiments/round2_verse' / path) == digest
        assert sha(REV12_WORK/'verse-rev12-zero-v1/bundle'/path)==digest
        if final:
            assert sha(RUN/'bundle'/path)==digest
    report = dict(baseline_commit=BASELINE, status='passed', sealed_files=len(inventory),
                  original_log_preserved=True, git_sha256=sha256(json.dumps(inventory,sort_keys=True).encode()).hexdigest(),
                  oss_objects=len(current), historical_metadata_sha256=old.history_layered.canonical(current),
                  p0_archives_cli_member_verified=checked,
                  v7_archive_cli_member_verified=dict(sha256=V7_DELIVERY, members=336, worker_members=393,
                                                      calibrated_calls=86, calibration_sha256=sha(RECEIPT)),
                  v6_archive_cli_member_verified=dict(sha256=V6_DELIVERY, members=334, worker_members=232,
                                                      gate_sha256=V6_GATE),
                  v5_archive_cli_member_verified=dict(sha256=V5_DELIVERY, members=333, worker_members=24),
                  v4_archive_cli_member_verified=dict(sha256=V4_DELIVERY, members=330, platform_members=3,
                                                       submitted_files_checked=298, bundle_pip_pin=False),
                  v3_archive_cli_member_verified=dict(sha256=V3_DELIVERY, members=331),
                  v2_archive_cli_member_verified=dict(sha256=V2_DELIVERY, members=330),
                  v1_archive_cli_member_verified=dict(sha256=V1_DELIVERY, members=329),
                  paid_archive_cli_member_verified=dict(sha256=PAID_DELIVERY, members=330), frozen_sha256=FROZEN, after_execution=final)
    if final:
        report['platform_audit'] = terminal_audit()
        report['rock_terminal_checks'] = (terminal_sandboxes(report)
                                          if report['platform_audit']['distinct_envelopes'] else [])
        from .deliver import public_value
        public_value(report)
    write(PUBLIC/'historical_integrity.json',report)
    print(len(inventory),len(current),len(checked),flush=True)


if __name__ == '__main__':
    import sys
    check('--final' in sys.argv)
