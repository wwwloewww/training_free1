"""Prepare one gated ROCK P3 worker using the verified Rev12 snapshot."""

import argparse
import ast
import re
import sys
import time
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

if __package__:
    from infra.oss import BUCKET, PREFIX
    from ..phase2b_rev8_relaunch import control
    from ..phase2b_rev12.prepare_zero import FROZEN, copy_snapshot
    from ..phase2c_0.common import REV12_WORK, sign_transfer
    from ..phase2c_0.prefetch import direct_store
    from ..phase2c_probes.orchestrator import freeze_source_split
    from .history import BASELINE, NAME, PUBLIC, ROOT, WORK, RUN, RUNS, AUTH_PATH, P0, PRIOR_DIR, read, sha, write
    from .policy import REPLAY, V13_NAME, verify, PRIOR, STAGE, TOTAL, V1_NAME, V2_NAME, V3_NAME, V4_NAME, V5_NAME, V6_NAME, V7_NAME, V8_NAME, V9_NAME, V10_NAME, V11_NAME, V12_NAME, EXCLUDED, MICRO, GATE_CASES

    # The shared Nebula submit and poll helpers both pass control.ENV explicitly.
    control.ENV = {k: v for k, v in os.environ.items()
                   if k.upper() not in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY')}

    LOCAL = Path(__file__).parent
    SOURCE = LOCAL.parent
    BUNDLE = RUN/'bundle'
    NAMES = ('bailian','rock')
    PREFIX_RUN = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
CODE = ('control.py', 'rock_api.py', 'rock_session.py', 'provider.py', 'probe_ledger.py', 'envelopes.py',
        'hardening_worker.py', 'preflight.py', 'policy.py', 'test_hardening.py', 'collect.py', 'deliver.py')


def prepare(route_path, rock_user_id):
    assert not (RUN/'submit.intent.json').exists() and not (RUN/'task.json').exists()
    offline_proof()
    integrity = read(PUBLIC / 'historical_integrity.json')
    assert integrity['status'] == 'passed' and integrity['baseline_commit'] == BASELINE
    assert integrity['after_execution'] is False
    verify(P0, AUTH_PATH)
    assert read(P0.parent/'phase2c1_orchestrator_preflight.json')['rounds_completed']==6
    assert read(P0.parent/'rock_production_gate.json')['status']=='passed'
    route = read(route_path)
    assert route['provider'] == 'bailian' and route['credential']['type'] == 'macos_keychain'
    assert set(route['credential']) == {'type', 'service', 'account'}
    from urllib.parse import urlsplit
    url = urlsplit(route['base_url'])
    assert url.scheme == 'https' and url.hostname.endswith('.aliyuncs.com') and not any((url.username, url.query, url.fragment))
    template, plan = build_bundle(BUNDLE, AUTH_PATH)
    configure(template, plan, route, rock_user_id)


def build_bundle(bundle, authorization):
    """Keep the outer directory private and make the copied snapshot usable by the engine UID."""
    bundle.mkdir(parents=True, mode=0o700, exist_ok=True)
    assert not bundle.is_symlink() and not (bundle.stat().st_mode & 0o077)
    # Build synchronously, before configuring any credentials or starting threads.
    previous = os.umask(0o022)
    try:
        template, plan = _copy_sources(bundle, authorization)
    finally:
        os.umask(previous)
    check_engine_config(bundle)
    return template, plan


def check_engine_config(bundle):
    conf = bundle / 'containers-stage1a.conf'
    assert conf.is_file() and not conf.is_symlink()
    assert conf.stat().st_mode & 0o777 == 0o644, 'Podman config must be readable by verse_engine'
    for path in bundle.glob('private-*'):
        assert path.is_file() and not path.is_symlink() and path.stat().st_mode & 0o777 == 0o600


def _copy_sources(bundle, authorization):
    template = copy_snapshot(REV12_WORK / 'verse-rev12-zero-v1', bundle)
    for name, digest in FROZEN.items():
        assert sha(bundle / name) == digest
    executor = bundle / 'phase2b_rev8_resume/native_executor.py'
    assert sha(executor) == REPLAY['executor']
    marker = "'max_tokens': 4096, 'system': system_prompt"
    assert executor.read_text().count(marker) == 1
    executor.write_text(executor.read_text().replace(marker, marker.replace('4096', '16384')))
    preflight = PUBLIC.parent / V13_NAME / 'kimi_contract_preflight.json'
    assert sha(preflight) == REPLAY['preflight']
    shutil.copyfile(preflight, bundle / 'sealed_preflight.json')
    setup = bundle / 'setup_rootless.py'
    old_isolation = "'--isolation=chroot','--network=host','--pull=never'"
    assert setup.read_text().count(old_isolation) == 1
    src = setup.read_text().replace(old_isolation, "'--isolation=oci','--network=none','--pull=never'")
    marker = "        info=json.loads(pod('nonroot_engine_info'"
    assert src.count(marker) == 1
    # The upload can alter modes. Verify the copy, never the private transfer files.
    setup.write_text(src.replace(marker, """        conf = ROOT / 'containers-stage1a.conf'
        assert not conf.is_symlink() and conf.is_file()
        conf.chmod(0o644)
        summary['engine_config_mode'] = format(conf.stat().st_mode & 0o777, '04o')
        assert summary['engine_config_mode'] == '0644'
        call('engine_config_readable', ['runuser','-u',username,'--','test','-r',str(conf)])
""" + marker))
    for name in CODE:
        shutil.copyfile(LOCAL / name, bundle / name)
    for path in (authorization, P0, P0.parent / 'native_request_bounds.json'):
        shutil.copyfile(path, bundle / path.name)
    (bundle / 'prior').mkdir(exist_ok=True)
    shutil.copyfile(PUBLIC.parent / V1_NAME / 'delivery_archive.json', bundle / 'prior/v1_delivery.json')
    shutil.copyfile(PUBLIC.parent / V2_NAME / 'delivery_archive.json', bundle / 'prior/v2_delivery.json')
    shutil.copyfile(PUBLIC.parent / V3_NAME / 'delivery_archive.json', bundle / 'prior/v3_delivery.json')
    shutil.copyfile(PUBLIC.parent / V4_NAME / 'delivery_archive.json', bundle / 'prior/v4_delivery.json')
    shutil.copyfile(PUBLIC.parent / V5_NAME / 'delivery_archive.json', bundle / 'prior/v5_delivery.json')
    shutil.copyfile(PUBLIC.parent / V6_NAME / 'delivery_archive.json', bundle / 'prior/v6_delivery.json')
    shutil.copyfile(PUBLIC.parent / V7_NAME / 'delivery_archive.json', bundle / 'prior/v7_delivery.json')
    shutil.copyfile(PUBLIC.parent / V8_NAME / 'delivery_archive.json', bundle / 'prior/v8_delivery.json')
    shutil.copyfile(PUBLIC.parent / V9_NAME / 'delivery_archive.json', bundle / 'prior/v9_delivery.json')
    shutil.copyfile(PUBLIC.parent / V10_NAME / 'delivery_archive.json', bundle / 'prior/v10_delivery.json')
    shutil.copyfile(PUBLIC.parent / V11_NAME / 'delivery_archive.json', bundle / 'prior/v11_delivery.json')
    shutil.copyfile(PUBLIC.parent / V12_NAME / 'delivery_archive.json', bundle / 'prior/v12_delivery.json')
    shutil.copyfile(PUBLIC / 'kimi_request_bounds.json', bundle / 'kimi_request_bounds.json')
    shutil.copyfile(PUBLIC / 'request_bound_calibration.json', bundle / 'request_bound_calibration.json')
    shutil.copyfile(PUBLIC.parent / V6_NAME / 'rock_two_wave_gate.json', bundle / 'prior/rock_two_wave_gate.json')
    for name in PRIOR:
        shutil.copyfile(PRIOR_DIR / name, bundle / 'prior' / name)
    write(bundle/'frozen_hashes.json',FROZEN)
    src = (SOURCE / 'phase2c_0/worker.py').read_text()
    start = src.index("        if operation == 'id110_sources':")
    end = src.index("        code = 0", start)
    src = src[:start] + """        if operation != 'phase2c_p3_hardening_v14':
            raise PermissionError('Unexpected operation')
        from hardening_worker import run
        run(root, output, cfg, progress)
""" + src[end:]
    original = "assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0"
    assert src.count(original) == 1
    src = src.replace(original, "assert cfg['model_calls_allowed'] is True and cfg['hard_token_budget'] == 2637863")
    src = src.replace("'phase': '2C-0'", "'phase': '2C-P3-hardening-v14'")
    (bundle / 'worker.py').write_text(src)
    plan = select_plan(bundle)
    write(bundle / 'swe_source_plan.json', plan)
    assert not (bundle / 'requirements.txt').exists()
    assert not any(re.search(rb'pip\s*==\s*24\.0\b', p.read_bytes(), re.I)
                   for p in bundle.rglob('*') if p.is_file())
    return template, plan


def select_plan(bundle):
    source = PUBLIC.parent / 'phase2a_preflight/compatibility_freeze.json'
    assert sha(source) == read(P0.parent / 'source_split_freeze.json')['source_manifest_sha256']
    rows = read(source)['rows']
    split = freeze_source_split(rows)
    ids = {r['instance_id']: r['case_id'] for r in rows if r['domain'] == 'swe' and r['role'] == 'val'}
    final = [ids[name] for name in split['final_validation']]
    cases = read(bundle / 'swe_slice_plan.json')['micro_validation3_case_ids']
    original = read(bundle / 'swe_source_plan.json')['cases']
    assert final == [*GATE_CASES[:-1], EXCLUDED]
    assert ids['ImperialCollegeLondon__proCAT-503'] == EXCLUDED
    assert ids['stellarmesh__stellarmesh-51'] == MICRO[0]
    assert ids['niconoe__pyinaturalist-643'] == MICRO[1]
    assert ids['aeye-lab__pymovements-1408'] == MICRO[2]
    final[11] = MICRO[2]
    assert not set(final).intersection((EXCLUDED, MICRO[0]))
    assert tuple(final) == GATE_CASES and tuple(cases) == MICRO
    assert len(final) == len(set(final)) == 12 and len(cases) == len(set(cases)) == 3
    assert set(final) & set(cases) == set(MICRO[1:]) and len(set(final + cases)) == 13
    records = {}
    for case in dict.fromkeys(final + cases):
        details = original[case]
        assert details['role'] == 'val'
        cached = details['image_cache']
        directory = cached['object_suffix'].split('/')[-2]
        assert re.fullmatch('[0-9a-f]{64}', directory)
        file, = (WORK.parent / 'phase2a').glob('*/' + directory + '/producer_receipt.json')
        row = read(file)
        assert row['sha256'] == cached['sha256'] and row['image_id'] == cached['image_id']
        image = row['reference'].rsplit(':', 1)[0] + '@' + row['manifest_digest']
        assert re.fullmatch(r'[^\s@]+@sha256:[0-9a-f]{64}', image)
        records[case] = dict(details, rock_image=image)
    return dict(cases=records, final_validation=final, micro_validation3_case_ids=cases)


def configure(template, plan, route, rock_user_id):
    bundle = BUNDLE
    store = direct_store()
    prefix = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    for name in ('status.json', 'results.tar.gz', 'setup-report.json','bailian-envelope.json','rock-envelope.json'):
        assert not store.object_exists(prefix + name)
    cases = plan['micro_validation3_case_ids']
    records = {case: plan['cases'][case] for case in cases}

    def old_get(key):
        if not key.startswith(PREFIX):
            raise PermissionError('Source capability outside the reviewed project')
        return store.sign_url('GET', key, 86400)

    assert str(rock_user_id).isdigit()
    rock_images = {case: details['rock_image'] for case, details in records.items()}
    nonces = {n: os.urandom(16).hex() for n in NAMES}
    keys = {n: prefix+n+'-envelope.json' for n in NAMES}
    cfg = {
        'operation': 'phase2c_p3_hardening_v14', 'hard_token_budget': TOTAL, 'model_calls_allowed': True,
        'base_url': route['base_url'], 'nonces': nonces, 'run_id': RUN.name,
        'replay_get': old_get(PREFIX + 'round2_verse/' + V13_NAME + '/delivery/evidence.tar.gz'),
        'swe_cases': cases, 'rock_images': rock_images, 'rock_user_id': rock_user_id,
        'status_put': store.sign_url('PUT', prefix + 'status.json', 86400, headers={'Content-Type': 'application/json'}),
        'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400,
                                      headers={'Content-Type': 'application/octet-stream'}),
        'envelope_get': {n:store.sign_url('GET',k,86400) for n,k in keys.items()},
        'prepared_inputs_get': old_get(read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']),
        'record_archives_get': {row['record_archive']['object_key']: old_get(row['record_archive']['object_key'])
                                for row in records.values()},
    }
    cfg['checkpoints'] = {}
    for i in (2, 0):
        target = prefix + f'grader-{i}.private.json'
        assert not store.object_exists(target)
        headers = {'Content-Type':'application/octet-stream', 'x-oss-forbid-overwrite':'true'}
        cfg['checkpoints'][str(i)] = dict(put=store.sign_url('PUT', target, 86400, headers=headers),
                                          get=store.sign_url('GET', target, 86400))
    for name, data in (('private-offline.json', cfg), ('private-transfer.json', sign_transfer(store, prefix))):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=True)
        write(path, data)
    locator = RUN / 'credential-locator.private.json'
    locator.touch(mode=0o600, exist_ok=True)
    write(locator, route['credential'])
    manifest = {
        'baseline_commit': BASELINE, 'hard_token_budget': TOTAL, 'files': {
            p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob('*'))
            if p.is_file() and not p.name.startswith('private-') and p.name != 'source-manifest.json'
        },
    }
    write(bundle / 'source-manifest.json', manifest)
    write(RUN / 'plan.json', {**{k: template[k] for k in ('project', 'queue', 'gpu', 'cpu', 'memory_mb')},
                              'run_id': RUN.name, 'stage': STAGE, 'bucket': BUCKET, 'prefix': prefix,
                              'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz',
                              'envelope_keys': keys, 'nonces': nonces,
                              'expected_gate_hashes': {'p0': sha(P0), 'authorization':sha(AUTH_PATH)},
                              'source_manifest': manifest})


def required_tests():
    tree = ast.parse((BUNDLE / 'test_hardening.py').read_bytes())
    names = {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith('test_')}
    assert names
    return names


def offline_proof():
    """Require one passing pytest result for every source and controller test."""
    log = WORK / 'local-schema/pytest.log'
    data = log.read_text()
    expected = []
    for path in LOCAL.rglob('test_*.py'):
        expected.extend(node.name for node in ast.walk(ast.parse(path.read_bytes()))
                        if isinstance(node, ast.FunctionDef) and node.name.startswith('test_'))
    passed = re.findall(r'::(test_\w+) PASSED', data)
    assert sorted(passed) == sorted(expected) and 'test_engine_mode_under_restrictive_umask' in passed
    assert re.search(rf'^=+ {len(passed)} passed in ', data, re.MULTILINE)
    return dict(tests=len(passed), sha256=sha(log))


def gate(run, plan, test=True, *, submitted=False):
    assert __debug__ and run == RUN and plan == read(RUN/'plan.json')
    assert plan['prefix']==PREFIX_RUN and plan['bucket']==BUCKET and plan['run_id']==RUN.name
    assert plan['stage'] == STAGE and plan['status_key'] == PREFIX_RUN + 'status.json'
    assert plan['results_key'] == PREFIX_RUN + 'results.tar.gz'
    cfg = read(BUNDLE / 'private-offline.json')
    from .hardening_worker import validate_inputs
    validate_inputs(BUNDLE, cfg)
    assert plan['nonces'] == cfg['nonces'] and len(set(plan['nonces'].values())) == 2
    assert cfg['run_id'] == RUN.name and cfg['operation'] == 'phase2c_p3_hardening_v14'
    assert cfg['hard_token_budget'] == TOTAL and cfg['model_calls_allowed'] is True
    assert plan['envelope_keys']=={n:PREFIX_RUN+n+'-envelope.json' for n in NAMES}
    assert plan['expected_gate_hashes']=={'p0':sha(P0),'authorization':sha(AUTH_PATH)}
    verify(P0,AUTH_PATH)
    manifest = read(BUNDLE / 'source-manifest.json')
    assert plan['source_manifest'] == manifest and manifest['baseline_commit'] == BASELINE
    assert manifest['hard_token_budget'] == TOTAL
    assert set(manifest['files']) == {p.relative_to(BUNDLE).as_posix() for p in BUNDLE.rglob('*')
                                     if p.is_file() and not p.name.startswith('private-')
                                     and p.name != 'source-manifest.json'}
    verify(BUNDLE / 'p0_acceptance.json', BUNDLE / 'authorization.json')
    for name, digest in plan['source_manifest']['files'].items():
        assert sha(BUNDLE / name) == digest
    if submitted:
        assert (run / 'task.json').is_file() and (run / 'submit.intent.json').is_file()
    else:
        check_engine_config(BUNDLE)
        for name in CODE:
            assert sha(LOCAL/name)==sha(BUNDLE/name)
    if test:
        proof = read(RUN/'unit.json')
        assert proof['tests'] == len(required_tests()) and proof['model_calls'] == 0
        assert proof['log_sha256'] == sha(RUN / 'unit.log')
        assert proof['locator_sha256'] == sha(RUN / 'credential-locator.private.json')
        assert proof['transfer_sha256'] == sha(BUNDLE / 'private-transfer.json')
        assert proof['passed'] and proof['manifest_sha256']==sha(BUNDLE/'source-manifest.json')
        assert proof['private_config_sha256']==sha(BUNDLE/'private-offline.json')


def audit_submission():
    """Bind the intent, unit proof and uploaded source to the terminal receipt."""
    task_row = read(RUN/'task.json')
    assert re.fullmatch('[0-9a-f]{32}', task_row['task_id']) and task_row['run_id'] == RUN.name
    intent = read(RUN/'submit.intent.json')
    assert intent['stage'] == STAGE and intent['algo'] == ALGO and intent['sys_env'] == PIP_ENV
    assert intent['manifest_sha256'] == sha(BUNDLE/'source-manifest.json')
    assert intent['unit_sha256'] == sha(RUN/'unit.json')
    gate(RUN, read(RUN / 'plan.json'), submitted=True)
    check_engine_config(BUNDLE)
    for name in CODE:
        if name == 'control.py' and sha(BUNDLE / name) != sha(LOCAL / name):
            # The submitted controller predates the terminal list spelling fix.
            # Verify its exact original bytes in addition to the signed-off manifest.
            assert sha(BUNDLE / name) == '31ca32001c3b1f883067783444ada1661843fa35e558337b2ce1652174d00ba8'
        else:
            assert sha(BUNDLE / name) == sha(LOCAL / name)


def tests():
    assert not (RUN / 'submit.intent.json').exists()
    plan = read(RUN/'plan.json')
    gate(RUN,plan,False)
    assert (WORK / 'local-schema/libsqlite326.dylib').is_file(), 'Build the SQLite 3.26 test library first'
    env = {'PATH':os.environ['PATH'],'PYTHONPATH':os.pathsep.join(map(str, (BUNDLE/'patched', WORK/'local-schema'))),
           'V14_SQLITE326':str(WORK/'local-schema/libsqlite326.dylib'),
           'TMPDIR':str(WORK)}
    cp = subprocess.run([sys.executable,'-B','-m','unittest','-v','test_hardening'], cwd=BUNDLE,
                        capture_output=True, text=True, env=env,timeout=180)
    log = cp.stdout+cp.stderr
    (RUN/'unit.log').write_text(log)
    if cp.returncode:
        print(log)
    count = log.count(' ... ok')
    assert cp.returncode == 0 and log.rstrip().endswith('OK')
    passed = re.findall(r'^(test_\w+) \(.*\) \.\.\. ok$', log, re.MULTILINE)
    assert set(passed) == required_tests() and len(passed) == count == len(set(passed))
    assert re.search(rf'^Ran {count} tests in ', log, re.MULTILINE)
    print(f'Bundled offline tests {count}/{count}, zero model calls', flush=True)
    write(RUN/'unit.json',dict(passed=True, tests=count, model_calls=0,
                               log_sha256=sha(RUN / 'unit.log'),
                               locator_sha256=sha(RUN / 'credential-locator.private.json'),
                               manifest_sha256=sha(BUNDLE/'source-manifest.json'),
                               transfer_sha256=sha(BUNDLE/'private-transfer.json'),
                               private_config_sha256=sha(BUNDLE/'private-offline.json')))


def transfer(plan,state):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from ..phase2b_rev8_resume.history_layered import full_read
    from .envelopes import transport
    gate(RUN,plan)
    assert state['step']=='awaiting_credentials' and not state['model_key_read']
    assert time.time()-state['heartbeat_unix'] < 100
    assert len(set(plan['nonces'].values()))==2
    keys = plan['envelope_keys']
    envelopes = {}
    loc = read(RUN/'credential-locator.private.json')
    locations = {'bailian':(loc['service'],loc['account']), 'rock':('rock-my_project',os.environ['USER'])}
    store = direct_store()
    assert not any(store.object_exists(k) for k in keys.values())
    for name in NAMES:
        row = state['public_keys'][name]
        pem = row['pem'].encode()
        assert hashlib.sha256(pem).hexdigest()==row['sha256'] and row['nonce']==plan['nonces'][name]
        key = serialization.load_pem_public_key(pem)
        assert isinstance(key,rsa.RSAPublicKey) and key.key_size==3072
        service,account = locations[name]
        secret = subprocess.check_output(['/usr/bin/security','find-generic-password','-s',service,
                                          '-a',account,'-w'],text=True,timeout=25).strip()
        assert secret
        envelopes[name] = transport().envelope(secret,pem,RUN.name,row['nonce'])
        del secret
    assert len({v['public_key_sha256'] for v in envelopes.values()})==2
    (RUN/'handoff.intent').touch(exist_ok=False)
    receipts = {}
    for name,value in envelopes.items():
        raw = json.dumps(value).encode()
        store.put_object(keys[name], raw, headers={'x-oss-forbid-overwrite': 'true'})
        receipts[name]=hashlib.sha256(raw).hexdigest()
        _,body=full_read(dict(key=keys[name],bytes=len(raw),sha256=receipts[name]),True)
        assert body==raw
    write(RUN/'credential_handoff.json',dict(envelope_sha256=receipts,distinct_nonces=True))


def cleanup(plan):
    store=direct_store()
    errors = []
    for key in plan['envelope_keys'].values():
        try:
            if store.object_exists(key):
                store.delete_object(key)
            if store.object_exists(key):
                raise RuntimeError('Ciphertext still present')
        except Exception as error:
            errors.append(type(error).__name__)
    if errors:
        raise RuntimeError('Unverified encrypted object cleanup')
    write(RUN/'credential_cleanup.json',dict(encrypted_objects_remaining=0,verified_unix=time.time()))


def watch(plan):
    last=None
    while True:
        try:
            platform,state=control.poll(RUN,plan,show=False)
        except (OSError,subprocess.TimeoutExpired,json.JSONDecodeError):
            time.sleep(10)
            continue
        state=state or {}
        current=(platform, *(state.get(k) for k in ('step','verified','rock_attempts','remaining','model_api_calls',
                                                    'api_tokens','unknown_requests','status','error_type')))
        if last!=current:
            print(current,flush=True)
            last=current
        received=all(state.get(n+'_credential_received') for n in NAMES)
        if platform in control.TERMINAL or received and not (RUN/'credential_cleanup.json').exists():
            cleanup(plan)
            if platform in control.TERMINAL:
                return
        if platform=='RUNNING' and state.get('step')=='awaiting_credentials' and not (RUN/'handoff.intent').exists():
            try:
                transfer(plan,state)
            except BaseException:
                if (RUN / 'handoff.intent').exists():
                    cleanup(plan)
                raise
        time.sleep(3 if not received else 30)



# MDL forwards sys_env to the generated XDL config. A shell export in worker.py
# would run after InstallAiScheduler. Keep these settings out of actor commands.
ALGO = 'pytorch260'
PIP_ENV = ('PIP_EXTRA_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/,'
           'PIP_DEFAULT_TIMEOUT=90,PIP_RETRIES=10,PIP_DISABLE_PIP_VERSION_CHECK=1')


def command(run, plan):
    assert (plan['project'], plan['queue'], plan['cpu'], plan['gpu'], plan['memory_mb']) == (
        'nebula_trial', 'nebula_dev', 12, 0, 24576)
    assert re.fullmatch(r'p3-hardening-v14(?:-retry1)?', run.name) and run.name == plan['run_id']
    return ['nebula-cli', 'run', 'mdl', '--nebula_project', plan['project'], '--queue', plan['queue'],
            '--nebula_work_dir', str((run / 'bundle').resolve()), '--worker_count', '1', '--worker_cpu', '12',
            '--worker_gpu', '0', '--worker_memory', '24576', '--algo_name', ALGO, '--sys_env', PIP_ENV,
            '--entry', 'worker.py', '--job_name', 'trainingfree1-' + run.name, '--max_failover_times', '0']


def submit_once(run, plan, cli, save):
    args = command(run, plan)
    intent = run / 'submit.intent.json'
    assert not intent.exists() and not (run / 'task.json').exists()
    checks = []
    for query in (['queue', 'list'], ['queue', 'show_quota'],
                  ['queue', 'jobs', '--queue', plan['queue'], '--status', 'RUNNING,QUEUING']):
        request = ['nebula-cli', *query, '--project', plan['project']]
        response = cli(request)
        response.check_returncode()
        if query[1] == 'list':
            assert plan['queue'] in response.stdout
        checks.append(dict(command=request[1:], unix=time.time(), output=response.stdout))
    resources = run / 'resource-query.private.json'
    resources.touch(mode=0o600, exist_ok=False)
    save(resources, checks)
    intent.touch(mode=0o600, exist_ok=False)
    save(intent, dict(stage=plan['stage'], gate_SHA=plan['expected_gate_hashes'], unix=time.time(),
                      cpu=12, gpu=0, algo=ALGO, sys_env=PIP_ENV, max_failover_times=0,
                      manifest_sha256=plan['manifest_sha256'], unit_sha256=plan['unit_sha256']))
    result = cli(args, timeout=240)
    logs = result.stdout + '\n' + result.stderr
    (run / 'submission.log').write_text(logs)
    ids = set(re.findall(r'\b[0-9a-f]{32}\b', re.sub(r'\x1b\[[0-9;]*m', '', logs)))
    if len(ids) != 1:
        raise RuntimeError('Reconcile the existing submission intent. Do not resubmit.')
    task_id = ids.pop()
    save(run / 'task.json', dict(task_id=task_id, run_id=plan['run_id'], submitted_unix=time.time()))
    print(json.dumps(dict(task_id=task_id, stage=plan['stage'], submit_exit=result.returncode)), flush=True)


def task(*args):
    cp = control.cli(['nebula-cli', 'task', *args, '--nebula_project', 'nebula_trial'])
    cp.check_returncode()
    return cp.stdout


def terminal_jobs(directories):
    found = {}
    for directory in RUNS:
        output = task('list', '--job_name', 'trainingfree1-' + directory.name, '--output', 'json', '--silent')
        if not output.strip() or 'No tasks found' in output:
            continue
        for row in json.loads(output):
            # Nebula list reports 'successful' while task get reports 'SUCCESS'.
            if row['status'].upper() == 'SUCCESSFUL':
                row = dict(row, status='SUCCESS', list_status=row['status'])
            assert row['status'].upper() in control.TERMINAL
            found[row['task_id']] = row
    # A submission rejected by the queue can have a task ID but no assigned job name.
    recent = json.loads(task('list', '--output', 'json', '--silent'))
    for directory in directories:
        record = read(directory / 'task.json')
        identifier = record['task_id']
        name = 'trainingfree1-' + directory.name
        if identifier not in found:
            row, = [r for r in recent if r['task_id'] == identifier]
            assert row['job_name'] is None and row['status'].upper() == 'FAILED'
            info = json.loads(task('get', identifier, '-e', '--output', 'json'))
            assert not info['containers'] and '--job_name=' + name in info['task']['nebulactl_cmd'].split()
            found[identifier] = dict(row, job_name=name)
        assert found[identifier]['job_name'] == name
    assert len(found) == len(directories)
    return found


def verify_preentry(directory):
    import oss2
    plan = read(directory / 'plan.json')
    assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{directory.name}/'
    assert not any((directory / f).exists() for f in
                   ('handoff.intent', 'credential_handoff.json', 'latest-status.json'))
    assert read(directory / 'credential_cleanup.json')['encrypted_objects_remaining'] == 0
    assert read(directory / 'platform-check.json')['status'] == 'FAILED'
    assert not list(oss2.ObjectIterator(direct_store(), prefix=plan['prefix']))
    return plan


def qualify():
    """Explicit, evidence-gated advance. Never invoked by watch or submit."""
    index = RUNS.index(RUN)
    assert index + 1 < len(RUNS) and not RUNS[index + 1].exists()
    plan = verify_preentry(RUN)
    gate(RUN, plan, submitted=True)
    rows = terminal_jobs(RUNS[:index + 1])
    identifier = read(RUN / 'task.json')['task_id']
    assert rows[identifier]['status'].upper() == 'FAILED'
    info = json.loads(task('get', identifier, '-e', '--output', 'json'))
    assert info['task']['status'].upper() == 'FAILED'
    failure = bootstrap_failure(info, identifier)
    proof = dict(task_id=identifier, status='FAILED', seconds=rows[identifier]['duration'], **failure,
                 worker_entry=False, handoff=False, rock_attempts=0, model_calls=0, tokens=0,
                 active_jobs=0, oss_prefix_empty=True,
                 records_sha256={n:sha(RUN/n) for n in ('unit.json', 'unit.log', 'task.json', 'submission.log',
                     'platform-check.json', 'submit.intent.json', 'credential_cleanup.json',
                     'bundle/source-manifest.json', 'plan.json')})
    write(RUN / 'preentry.json', proof)


def bootstrap_failure(info, identifier):
    assert info['task_submit']['submit_job_config']['max_failover_times'] == 0
    assert len(info['containers']) == 2
    assert {c['role']: int(c['exitCode']) for c in info['containers']} == {'scheduler': 1, 'worker': 143}
    logs = {}
    for role in ('worker-0', 'scheduler-0'):
        for stream in ('stderr', 'stdout'):
            data = task('logs', identifier, '--container_id', role, '--head', '4096', '-t', stream)
            assert 0 < len(data.encode()) < 4096 * 1024 and 'worker.py' not in data
            logs[role + '_' + stream] = data
    error = re.search(r'ERROR: No matching distribution found for ([\w.=+-]+)', logs['scheduler-0_stderr'])
    assert error and 'pip install' in logs['worker-0_stderr']
    assert 'InstallAiScheduler' in logs['scheduler-0_stderr']
    assert 'InstallAiScheduler' in logs['worker-0_stderr']
    return dict(reason='scheduler_install', scheduler_dependency=error[1],
                logs_sha256={k: hashlib.sha256(v.encode()).hexdigest() for k,v in logs.items()})


def check_prior(plan):
    previous = RUNS[:RUNS.index(RUN)]
    used = set(plan['nonces'].values())
    proofs = []
    for directory in previous:
        original = verify_preentry(directory)
        proof = read(directory / 'preentry.json')
        assert proof['task_id'] == read(directory / 'task.json')['task_id']
        assert proof['worker_entry'] is proof['handoff'] is False
        assert proof['tokens'] == proof['rock_attempts'] == proof['model_calls'] == proof['active_jobs'] == 0
        assert all(sha(directory / n) == h for n,h in proof['records_sha256'].items())
        files = original['source_manifest']['files']
        assert set(files) == set(plan['source_manifest']['files'])
        for name, digest in files.items():
            assert sha(directory / 'bundle' / name) == digest
            if name not in ('control.py', 'test_hardening.py', 'deliver.py'):
                assert plan['source_manifest']['files'][name] == digest
        assert used.isdisjoint(original['nonces'].values())
        used.update(original['nonces'].values())
        proofs.append(proof)
    return proofs


def submit(plan):
    gate(RUN, plan)
    offline_proof()
    check_prior(plan)
    terminal_jobs(RUNS[:RUNS.index(RUN)])
    submit_once(RUN, dict(plan, manifest_sha256=sha(BUNDLE/'source-manifest.json'),
                          unit_sha256=sha(RUN/'unit.json')), control.cli, write)


def audit_platform(shutdown):
    previous = check_prior(read(RUN / 'plan.json'))
    rows = terminal_jobs(RUNS[:len(previous) + 1])
    identifier = read(RUN / 'task.json')['task_id']
    row = rows[identifier]
    assert identifier == shutdown['task_id'] and row['status'].upper() == shutdown['nebula_status']
    info = json.loads(task('get', identifier, '-e', '--output', 'json'))
    config = info['task_submit']['submit_job_config']
    assert config['algo_name'] == ALGO and config['max_failover_times'] == 0
    assert config['script'] == 'worker.py' and config['scheduler_queue'] == 'nebula_dev'
    assert int(info['application']['workerNum']) == 1
    assert all(config['worker'][k] == n for k,n in
               dict(cpu_cores=12, gpu_cores=0, instance_num=1, memory_m=24576).items())
    assert read(RUN / 'credential_cleanup.json')['encrypted_objects_remaining'] == 0
    if shutdown['both_received']:
        envelopes = len(set(read(RUN / 'credential_handoff.json')['envelope_sha256'].values()))
        assert envelopes == 2
    else:
        assert shutdown['failed_step'] == 'setup_rootless' and row['status'].upper() == 'FAILED'
        assert not any((RUN / f).exists() for f in ('credential_handoff.json', 'handoff.intent'))
        envelopes = 0
    import oss2
    assert not any(obj.key.endswith('-envelope.json') for obj in oss2.ObjectIterator(
        direct_store(), prefix=PREFIX + f'round2_verse/{NAME}/'))
    scheduler = task('logs', identifier, '--container_id', 'scheduler-0', '--head', '4096', '-t', 'stdout')
    return dict(matching_jobs=len(rows), list_status=row.get('list_status', row['status']), active_jobs=0, preentry_retries=len(previous), step2_retries=0,
                previous=previous, max_failover_times=0, algo=ALGO, nebula_seconds=row['duration'],
                distinct_envelopes=envelopes, sys_env_applied=all(
                    part in config.get('sys_env', '') for part in PIP_ENV.split(',')),
                scheduler_log_sha256=hashlib.sha256(scheduler.encode()).hexdigest(),
                scheduler_extra_index_seen='mirrors.aliyun.com/pypi/simple' in scheduler,
                image_sha256=hashlib.sha256(config['docker_image'].encode()).hexdigest())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','tests','submit','watch','poll','qualify'))
    parser.add_argument('--api-config',type=Path)
    args=parser.parse_args()
    if args.action == 'qualify':
        return qualify()
    if args.action=='prepare':
        uid=next(x.partition('=')[2].strip() for x in (Path.home()/'.nebulactl/config.ini').read_text().splitlines()
                 if x.partition('=')[0].strip() == 'user_id')
        if not args.api_config:
            parser.error('--api-config is required for prepare')
        prepare(args.api_config,uid)
        tests()
        return
    if args.action=='tests':
        return tests()
    plan=read(RUN/'plan.json')
    gate(RUN,plan)
    if args.action=='poll':
        platform, state = control.poll(RUN, plan, show=True)
        if platform in control.TERMINAL or all((state or {}).get(n + '_credential_received') for n in NAMES):
            cleanup(plan)
        return
    if args.action=='submit':
        submit(plan)
    try:
        watch(plan)
    finally:
        if (RUN/'handoff.intent').exists() and not (RUN/'credential_cleanup.json').exists():
            cleanup(plan)


if __name__=='__main__':
    main()
