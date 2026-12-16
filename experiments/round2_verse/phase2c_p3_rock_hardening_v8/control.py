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

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch import control
from ..phase2b_rev12.prepare_zero import FROZEN, copy_snapshot
from ..phase2c_0.common import REV12_WORK, sign_transfer
from ..phase2c_0.prefetch import direct_store
from ..phase2c_probes.orchestrator import freeze_source_split
from .history import BASELINE, NAME, PUBLIC, ROOT, WORK, RUN, AUTH_PATH, P0, PRIOR_DIR, read, sha, write
from .policy import verify, PRIOR, STAGE, TOTAL, V1_NAME, V2_NAME, V3_NAME, V4_NAME, V5_NAME, V6_NAME, V7_NAME, EXCLUDED, MICRO, GATE_CASES

# The shared Nebula submit and poll helpers both pass control.ENV explicitly.
control.ENV = {k: v for k, v in os.environ.items()
               if k.upper() not in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY')}

LOCAL = Path(__file__).parent
SOURCE = LOCAL.parent
BUNDLE = RUN/'bundle'
NAMES = ('bailian','rock')
PREFIX_RUN = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
CODE = ('rock_api.py', 'rock_session.py', 'provider.py', 'probe_ledger.py', 'envelopes.py',
        'hardening_worker.py', 'policy.py', 'test_hardening.py', 'collect.py', 'deliver.py')


def prepare(route_path, rock_user_id):
    assert not (RUN/'submit.intent.json').exists() and not (RUN/'task.json').exists()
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
    bundle.mkdir(parents=True, mode=0o700, exist_ok=True)
    template = copy_snapshot(REV12_WORK / 'verse-rev12-zero-v1', bundle)
    for name, digest in FROZEN.items():
        assert sha(bundle / name) == digest
    setup = bundle / 'setup_rootless.py'
    old_isolation = "'--isolation=chroot','--network=host','--pull=never'"
    assert setup.read_text().count(old_isolation) == 1
    setup.write_text(setup.read_text().replace(old_isolation, "'--isolation=oci','--network=none','--pull=never'"))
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
    shutil.copyfile(PUBLIC / 'request_bound_calibration.json', bundle / 'request_bound_calibration.json')
    shutil.copyfile(PUBLIC.parent / V6_NAME / 'rock_two_wave_gate.json', bundle / 'prior/rock_two_wave_gate.json')
    for name in PRIOR:
        shutil.copyfile(PRIOR_DIR / name, bundle / 'prior' / name)
    write(bundle/'frozen_hashes.json',FROZEN)
    src = (SOURCE / 'phase2c_0/worker.py').read_text()
    start = src.index("        if operation == 'id110_sources':")
    end = src.index("        code = 0", start)
    src = src[:start] + """        if operation != 'phase2c_p3_hardening_v8':
            raise PermissionError('Unexpected operation')
        from hardening_worker import run
        run(root, output, cfg, progress)
""" + src[end:]
    original = "assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0"
    assert src.count(original) == 1
    src = src.replace(original, "assert cfg['model_calls_allowed'] is True and cfg['hard_token_budget'] == 3000000")
    src = src.replace("'phase': '2C-0'", "'phase': '2C-P3-hardening-v8'")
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
        'operation': 'phase2c_p3_hardening_v8', 'hard_token_budget': TOTAL, 'model_calls_allowed': True,
        'base_url': route['base_url'], 'nonces': nonces, 'run_id': RUN.name,
        'swe_cases': cases, 'rock_images': rock_images, 'rock_user_id': rock_user_id,
        'status_put': store.sign_url('PUT', prefix + 'status.json', 86400, headers={'Content-Type': 'application/json'}),
        'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400,
                                      headers={'Content-Type': 'application/octet-stream'}),
        'envelope_get': {n:store.sign_url('GET',k,86400) for n,k in keys.items()},
        'prepared_inputs_get': old_get(read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']),
        'record_archives_get': {row['record_archive']['object_key']: old_get(row['record_archive']['object_key'])
                                for row in records.values()},
    }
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


def gate(run, plan, test=True):
    assert __debug__ and run == RUN and plan == read(RUN/'plan.json')
    assert plan['prefix']==PREFIX_RUN and plan['bucket']==BUCKET and plan['run_id']==RUN.name
    assert plan['stage'] == STAGE and plan['status_key'] == PREFIX_RUN + 'status.json'
    assert plan['results_key'] == PREFIX_RUN + 'results.tar.gz'
    cfg = read(BUNDLE / 'private-offline.json')
    from .hardening_worker import validate_inputs
    validate_inputs(BUNDLE, cfg)
    assert plan['nonces'] == cfg['nonces'] and len(set(plan['nonces'].values())) == 2
    assert cfg['run_id'] == RUN.name and cfg['operation'] == 'phase2c_p3_hardening_v8'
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


def tests():
    plan = read(RUN/'plan.json')
    gate(RUN,plan,False)
    env = {'PATH':os.environ['PATH'],'PYTHONPATH':os.pathsep.join(map(str, (BUNDLE/'patched', WORK/'local-schema'))),
           'V8_SQLITE326':str(WORK/'local-schema/libsqlite326.dylib'),
           'TMPDIR':str(WORK)}
    cp = subprocess.run([sys.executable,'-B','-m','unittest','-v','test_hardening'], cwd=BUNDLE,
                        capture_output=True, text=True, env=env,timeout=180)
    log = cp.stdout+cp.stderr
    (RUN/'unit.log').write_text(log)
    print(log)
    count = log.count(' ... ok')
    assert cp.returncode == 0 and log.rstrip().endswith('OK')
    passed = re.findall(r'^(test_\w+) \(.*\) \.\.\. ok$', log, re.MULTILINE)
    assert set(passed) == required_tests() and len(passed) == count == len(set(passed))
    assert re.search(rf'^Ran {count} tests in ', log, re.MULTILINE)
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','tests','submit','watch','poll'))
    parser.add_argument('--api-config',type=Path)
    args=parser.parse_args()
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
        if RUN.name.endswith('-retry1'):
            from .preentry import check_retry
            check_retry(plan)
        original = control.passed_gates
        try:
            control.passed_gates = gate
            control.submit(RUN, plan)
        finally:
            control.passed_gates = original
    try:
        watch(plan)
    finally:
        if (RUN/'handoff.intent').exists() and not (RUN/'credential_cleanup.json').exists():
            cleanup(plan)


if __name__=='__main__':
    main()
