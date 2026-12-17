"""Validate the accepted Git tree, immutable OSS inventory and all P0 and paid deliveries."""
import io
import subprocess
import tarfile
import json
from hashlib import sha256
from infra.oss import BUCKET, PREFIX
from ..phase2c_probes import history as old
from ..phase2c_0.common import read, write, sha, ROOT, REV12_WORK
from ..phase2c_p3_rock_hardening_v10.policy import AUTH as PRIOR_AUTH
from ..phase2c_p3_rock_hardening_v11.policy import AUTH as V11_AUTH
from ..phase2c_p3_rock_hardening_v12.policy import AUTH as V12_AUTH
from .policy import V13_NAME, V13_RECEIPT, V13_DELIVERY, REPLAY
from .policy import V12_NAME, V12_DELIVERY, V12_RECEIPT
from .policy import V11_NAME, V11_DELIVERY, V11_RECEIPT, pinned
from .policy import V10_NAME, V10_DELIVERY, V10_RECEIPT, KIMI_SHA
from .policy import BASELINE, DELIVERY, PAID_DELIVERY, NAME, FROZEN, AUTH, verify, V1_NAME, V1_DELIVERY, V2_NAME, V2_DELIVERY, V3_NAME, V3_DELIVERY, V4_NAME, V4_DELIVERY, V5_NAME, V5_DELIVERY, V6_NAME, V6_DELIVERY, V6_GATE, V7_NAME, V7_DELIVERY, V8_NAME, V8_DELIVERY, V9_NAME, V9_DELIVERY, CALIBRATION, BOUNDS_SHA

WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
RUNS = tuple(WORK / ('p3-hardening-v14' + (f'-retry{i}' if i else ''))
             for i in range(AUTH['max_preentry_submissions']))
RUN = RUNS[0]
for candidate in RUNS[1:]:
    if not (RUN / 'preentry.json').exists():
        break
    RUN = candidate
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
        for row in read(PUBLIC / 'cell3a_swe_kimi_source3.json')['source_cases']:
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
        if exp not in sandbox['created']:
            assert attempt['reclaimed_verified_zero'] and attempt['outcome'] != 'running'
            from .collect import rock_zero
            assert rock_zero([exp]) == [0]
            return dict(slot=attempt['slot'], stage=attempt['stage'], attempt=attempt['attempt'],
                        state='no_id_zero_active', alive=False)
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
    import zipfile
    from .control import audit_platform, control
    shutdown = read(PUBLIC / 'final_process_shutdown.json')
    audit = audit_platform(shutdown)
    assert audit['sys_env_applied'] and audit['scheduler_extra_index_seen']
    audit['bootstrap'] = {}
    # The terminal round filter starts after installation. Inspect both full
    # streams in memory and retain only hashes and verified package facts.
    folder = WORK / 'local-schema/logcheck'
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = folder / (shutdown['task_id'] + '-logs.zip')
    if not path.exists():
        control.cli(['nebula-cli', '-j', 'nebula_trial', 'task', 'download-logs',
                     shutdown['task_id'], '--output', str(folder)]).check_returncode()
    with zipfile.ZipFile(path) as archive:
        assert archive.testzip() is None
        streams = {}
        for role in ('scheduler', 'worker'):
            name, = [n for n in archive.namelist() if '-' + role in n and n.endswith('-0-stdout')]
            streams[role] = archive.read(name)
    for role, raw in streams.items():
        log = raw.decode(errors='replace')
        installed = [line.split('Successfully installed ', 1)[1].split()
                     for line in log.splitlines() if 'Successfully installed ' in line]
        assert all(any(pkg in line for line in installed) for pkg in ('pip-24.0', 'tornado-6.1'))
        audit['bootstrap'][role] = dict(stdout_sha256=sha256(raw).hexdigest(), pip='24.0', tornado='6.1')
    return audit


def publish_case_diagnostics():
    """Keep traceback frames in private worker evidence only."""
    from .collect import SOURCE
    from .deliver import public_value
    path = PUBLIC / SOURCE
    swe = read(path)

    def redact(value):
        if isinstance(value, dict):
            frames = value.pop('frames', [])
            if (value.get('error_type') == 'ValueError' and value.get('broker_HTTP_status') == 400
                    and value.get('provider_HTTP_status') is None and frames
                    and frames[-1].endswith(':request_bound')):
                value['reason'] = 'local_input_ceiling_exceeded'
                value['input_ceiling'] = AUTH['input_ceiling']
            for child in value.values():
                redact(child)
        elif isinstance(value, list):
            for child in value:
                redact(child)

    redact(swe)
    public_value(swe)
    write(path, swe)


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
            assert auth[field] == (AUTH['combined_limit'] if field == 'max_total_tokens' else AUTH[field])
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
            assert auth[field] == (AUTH['combined_limit'] if field == 'max_total_tokens' else AUTH[field])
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
                      'max_total_tokens', 'reservation_floor', 'swe_source3_capacity'):
            assert auth[field] == (AUTH['combined_limit'] if field == 'max_total_tokens' else AUTH[field])
        assert auth['api_concurrency_cap'] == 3 and AUTH['api_concurrency_cap'] == 2
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v6['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=v6['worker_members'])) == 232
    with tarfile.open(fileobj=io.BytesIO(nested)) as t:
        assert sha256(t.extractfile('output/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
    from ..phase2c_p3_rock_hardening_v8.calibrate import compute, RECEIPT
    from ..phase2c_p3_rock_hardening_v10.provider import request_bound
    v7 = read(PUBLIC.parent / V7_NAME / 'delivery_archive.json')
    proof = dict(v7, kind=NAME, layout='delivery', key=PREFIX + v7['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V7_DELIVERY and old.history_layered.members(raw, proof) == 336
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v7 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth == read(PUBLIC.parent / V7_NAME / 'authorization.json')
        for field in auth.keys() - {'stage', 'ledger', 'baseline_commit'}:
            assert auth[field] == PRIOR_AUTH[field], field
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v7['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=v7['worker_members'])) == 393
    with tarfile.open(fileobj=io.BytesIO(nested)) as t:
        assert compute(t, request_bound) == read(RECEIPT)
    v8 = read(PUBLIC.parent / V8_NAME / 'delivery_archive.json')
    proof = dict(v8, kind=NAME, layout='delivery', key=PREFIX + v8['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V8_DELIVERY and old.history_layered.members(raw, proof) == 339
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v8 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth == read(PUBLIC.parent / V8_NAME / 'authorization.json')
        for field in auth.keys() - {'stage', 'ledger', 'baseline_commit'}:
            assert auth[field] == PRIOR_AUTH[field], field
        for part in ('submitted', 'light_results'):
            assert sha256(t.extractfile(part + '/request_bound_calibration.json').read()).hexdigest() == CALIBRATION
        nested = t.extractfile('platform/bootstrap.tar.gz').read()
        assert sha256(nested).hexdigest() == v8['platform_sha256']
        assert old.history_layered.members(nested, dict(proof, members=12)) == 12
        failed = json.load(t.extractfile('light_results/bootstrap_failure.json'))
        assert failed == read(PUBLIC.parent / V8_NAME / 'bootstrap_failure.json')
        assert failed['step2_attempts'] == 0
    v9 = read(PUBLIC.parent / V9_NAME / 'delivery_archive.json')
    proof = dict(v9, kind=NAME, layout='delivery', key=PREFIX + v9['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V9_DELIVERY and old.history_layered.members(raw, proof) == 356
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v9 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        auth = json.load(t.extractfile('light_results/authorization.json'))
        assert auth == read(PUBLIC.parent / V9_NAME / 'authorization.json')
        for field in auth.keys() - {'stage', 'ledger', 'baseline_commit', 'max_preentry_submissions'}:
            assert auth[field] == PRIOR_AUTH[field], field
        assert auth['max_preentry_submissions'] == 3 and AUTH['max_preentry_submissions'] == 2
        for part in ('submitted', 'light_results'):
            assert sha256(t.extractfile(part + '/request_bound_calibration.json').read()).hexdigest() == CALIBRATION
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        failed = json.load(t.extractfile('light_results/setup_failure.json'))
        assert failed == read(PUBLIC.parent / V9_NAME / 'setup_failure.json')
        assert failed['step2_attempts'] == failed['model_calls'] == failed['tokens'] == 0
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v9['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=7)) == 7
    v10 = read(PUBLIC.parent / V10_NAME / 'delivery_archive.json')
    proof = dict(v10, kind=NAME, layout='delivery', key=PREFIX + v10['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V10_DELIVERY and old.history_layered.members(raw, proof) == 346
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v10 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        assert json.load(t.extractfile('light_results/authorization.json')) == PRIOR_AUTH
        assert json.load(t.extractfile('light_results/cross_family_final_roster.json'))['cell_3a_swe']['conclusion'] == 'not_admitted'
        for part in ('submitted', 'light_results'):
            assert sha256(t.extractfile(part + '/request_bound_calibration.json').read()).hexdigest() == CALIBRATION
        assert sha256(t.extractfile('submitted/native_request_bounds.json').read()).hexdigest() == BOUNDS_SHA
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v10['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=458)) == 458
    v12_dir = PUBLIC.parent / V12_NAME
    v12 = pinned(v12_dir / 'delivery_archive.json', V12_RECEIPT)
    proof = dict(v12, kind=NAME, layout='delivery', key=PREFIX + v12['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V12_DELIVERY and old.history_layered.members(raw, proof) == 353
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v12 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        assert json.load(t.extractfile('light_results/authorization.json')) == V12_AUTH == read(v12_dir / 'authorization.json')
        for part in ('submitted', 'light_results'):
            assert sha256(t.extractfile(part + '/request_bound_calibration.json').read()).hexdigest() == CALIBRATION
            assert sha256(t.extractfile(part + '/kimi_request_bounds.json').read()).hexdigest() == V12_AUTH['kimi_bounds_sha256']
        assert sha256(t.extractfile('submitted/native_request_bounds.json').read()).hexdigest() == BOUNDS_SHA
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        for name, expected in FROZEN.items():
            assert sha256(t.extractfile('submitted/' + name).read()).hexdigest() == expected
        previous = json.load(t.extractfile('light_results/kimi_contract_preflight.json'))
        assert previous == read(v12_dir / 'kimi_contract_preflight.json')
        assert previous['status'] == 'failed' and previous['events'][-1]['http_status'] == 400
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v12['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=20)) == 20
    v12_prefix = OWN.replace(NAME, V12_NAME)
    v13 = pinned(PUBLIC.parent / V13_NAME / 'delivery_archive.json', V13_RECEIPT)
    proof = dict(v13, kind=NAME, layout='delivery', key=PREFIX + v13['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V13_DELIVERY and old.history_layered.members(raw, proof) == 354
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v13 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v13['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=320)) == 320
        assert sha256(t.extractfile('light_results/kimi_contract_preflight.json').read()).hexdigest() == REPLAY['preflight']
        tokens = json.load(t.extractfile('light_results/token_summary.json'))
        assert tokens['confirmed_tokens'] == 362137 and tokens['retained_reservations'] == 0
    with tarfile.open(fileobj=io.BytesIO(nested)) as t:
        actor = t.extractfile('output/s-2/actors/2001-executor/output/actor_result.json').read()
        assert sha256(actor).hexdigest() == REPLAY['actor']
        assert sha256(json.loads(actor)['patch'].encode()).hexdigest() == REPLAY['patch_sha256']
    assert pre_v13 == {k:v for k,v in current.items() if not k.startswith(OWN.replace(NAME,V13_NAME))}
    assert pre_v12 == {k: v for k, v in pre_v13.items() if not k.startswith(v12_prefix)}
    v11_dir = PUBLIC.parent / V11_NAME
    v11 = pinned(v11_dir / 'delivery_archive.json', V11_RECEIPT)
    proof = dict(v11, kind=NAME, layout='delivery', key=PREFIX + v11['object_suffix'])
    digest, raw = old.history_layered.full_read(proof, True)
    assert digest == V11_DELIVERY and old.history_layered.members(raw, proof) == 352
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        pre_v11 = json.load(t.extractfile('audit/baseline.private.json'))['oss']
        assert json.load(t.extractfile('light_results/authorization.json')) == V11_AUTH == read(v11_dir / 'authorization.json')
        for part in ('submitted', 'light_results'):
            assert sha256(t.extractfile(part + '/request_bound_calibration.json').read()).hexdigest() == CALIBRATION
            assert sha256(t.extractfile(part + '/kimi_request_bounds.json').read()).hexdigest() == V11_AUTH['kimi_bounds_sha256']
        assert sha256(t.extractfile('submitted/native_request_bounds.json').read()).hexdigest() == BOUNDS_SHA
        assert sha256(t.extractfile('light_results/rock_two_wave_gate.json').read()).hexdigest() == V6_GATE
        for name, expected in FROZEN.items():
            assert sha256(t.extractfile('submitted/' + name).read()).hexdigest() == expected
        previous = json.load(t.extractfile('light_results/kimi_contract_preflight.json'))
        assert previous == read(v11_dir / 'kimi_contract_preflight.json')
        assert previous['status'] == 'failed' and previous['events'][-1]['http_status'] == 429
        nested = t.extractfile('worker/worker-evidence.tar.gz').read()
        assert sha256(nested).hexdigest() == v11['worker_sha256']
        assert old.history_layered.members(nested, dict(proof, layout='output', members=22)) == 22
    v11_prefix = OWN.replace(NAME, V11_NAME)
    assert pre_v11 == {k: v for k, v in pre_v12.items() if not k.startswith(v11_prefix)}
    v10_prefix = OWN.replace(NAME, V10_NAME)
    assert pre_v10 == {k: v for k, v in pre_v11.items() if not k.startswith(v10_prefix)}
    v9_prefix = OWN.replace(NAME, V9_NAME)
    assert pre_v9 == {k: v for k, v in pre_v10.items() if not k.startswith(v9_prefix)}
    v8_prefix = OWN.replace(NAME, V8_NAME)
    assert pre_v8 == {k: v for k, v in pre_v9.items() if not k.startswith(v8_prefix)}
    v7_prefix = OWN.replace(NAME, V7_NAME)
    v6_prefix = OWN.replace(NAME, V6_NAME)
    assert pre_v7 == {k: v for k, v in pre_v8.items() if not k.startswith(v7_prefix)}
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
                  v13_archive_cli_member_verified=dict(sha256=V13_DELIVERY,members=354,worker_members=320),
                  v12_archive_cli_member_verified=dict(sha256=V12_DELIVERY, receipt_sha256=V12_RECEIPT,
                                                       members=353, worker_members=20),
                  v11_archive_cli_member_verified=dict(sha256=V11_DELIVERY, receipt_sha256=V11_RECEIPT,
                                                       members=352, worker_members=22),
                  v10_archive_cli_member_verified=dict(sha256=V10_DELIVERY, receipt_sha256=V10_RECEIPT,
                                                       members=346, worker_members=458),
                  kimi_bounds_sha256=KIMI_SHA, sealed_native_bounds_sha256=BOUNDS_SHA,
                  v9_archive_cli_member_verified=dict(sha256=V9_DELIVERY, members=356, worker_members=7,
                                                      calibration_sha256=CALIBRATION, step2_attempts=0),
                  v8_archive_cli_member_verified=dict(sha256=V8_DELIVERY, members=339, platform_members=12,
                                                      calibration_sha256=CALIBRATION, step2_attempts=0),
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
        publish_case_diagnostics()
    write(PUBLIC/'historical_integrity.json',report)
    print(len(inventory),len(current),len(checked),flush=True)


if __name__ == '__main__':
    import sys
    check('--final' in sys.argv)
