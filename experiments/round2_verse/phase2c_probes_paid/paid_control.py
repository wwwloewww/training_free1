"""Prepare one serial P1–P3 worker after verified P0 admission."""

import argparse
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
from .history import BASELINE, NAME, PUBLIC, ROOT, WORK, RUN, PAID, P0, read, sha, write
from .policy import verify, AUTH

LOCAL = Path(__file__).parent
SOURCE = LOCAL.parent
BUNDLE = RUN/'bundle'
NAMES = ('bailian','rock')
PREFIX_RUN = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
CODE = ('rock_api.py', 'rock_session.py', 'provider.py', 'probe_ledger.py', 'envelopes.py',
        'swe_probe.py', 'model_probes.py', 'paid_worker.py', 'policy.py', 'test_paid.py')


def prepare(route_path, rock_user_id):
    assert not (RUN/'submit.intent.json').exists() and not (RUN/'task.json').exists()
    assert read(PUBLIC/'historical_integrity.json')['status']=='passed'
    verify(P0, PAID)
    assert read(P0.parent/'phase2c1_orchestrator_preflight.json')['rounds_completed']==6
    assert read(P0.parent/'rock_production_gate.json')['status']=='passed'
    route = read(route_path)
    assert route['provider'] == 'bailian' and route['credential']['type'] == 'macos_keychain'
    assert set(route['credential']) == {'type', 'service', 'account'}
    bundle = RUN / 'bundle'
    bundle.mkdir(parents=True, mode=0o700, exist_ok=True)
    from urllib.parse import urlsplit
    url = urlsplit(route['base_url'])
    assert url.scheme=='https' and url.hostname.endswith('.aliyuncs.com') and not any((url.username,url.query,url.fragment))
    template = copy_snapshot(REV12_WORK / 'verse-rev12-zero-v1', bundle)
    for name, digest in FROZEN.items():
        assert sha(bundle / name) == digest
    setup = bundle / 'setup_rootless.py'
    old_isolation = "'--isolation=chroot','--network=host','--pull=never'"
    assert setup.read_text().count(old_isolation) == 1
    setup.write_text(setup.read_text().replace(old_isolation, "'--isolation=oci','--network=none','--pull=never'"))
    for name in CODE:
        shutil.copyfile(LOCAL / name, bundle / name)
    for path in (PAID, P0, P0.parent/'native_request_bounds.json'):
        shutil.copyfile(path, bundle/path.name)
    spec = read(PUBLIC.parent / 'phase2c_0/cross_family_unlock_proposal.json')['cell_3b_coach']
    for name in ('per_model_fuse_tokens','proposed_max_completion_tokens','current_disposition'):
        del spec[name]
    spec.update(reserved_plus_confirmed_global_fuse_tokens=1500000, model_limits=AUTH['model_limits']['2C-P1'],
                output_limits=AUTH['output_limits']['2C-P1'])
    write(bundle / 'cell3b_spec.json', spec)
    write(bundle/'frozen_hashes.json',FROZEN)
    src = (SOURCE / 'phase2c_0/worker.py').read_text()
    old_branch = "        elif operation == 'forensics_and_tests':"
    assert src.count(old_branch) == 1
    src = src.replace(old_branch, """        elif operation == 'phase2c_probes_metered':
            from paid_worker import run
            run(root, output, cfg, progress)
""" + old_branch)
    src = src.replace("assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0",
                      "assert cfg['model_calls_allowed'] is True and cfg['hard_token_budget'] == 6000000")
    src = src.replace("'phase': '2C-0'", "'phase': '2C-P1/P2/P3'")
    src = src.replace('        if operation ==', '        assert operation == "phase2c_probes_metered"\n        if operation ==', 1)
    (bundle / 'worker.py').write_text(src)
    store = direct_store()
    prefix = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    for name in ('status.json', 'results.tar.gz', 'setup-report.json','bailian-envelope.json','rock-envelope.json'):
        assert not store.object_exists(prefix + name)
    cases = read(bundle / 'swe_slice_plan.json')['micro_validation3_case_ids']
    original_plan = read(bundle / 'swe_source_plan.json')
    assert len(cases) == len(set(cases)) == 3
    records = {key: original_plan['cases'][key] for key in cases}
    assert all(row['role'] == 'val' for row in records.values())
    write(bundle / 'swe_source_plan.json', {'cases': records})

    def old_get(key):
        if not key.startswith(PREFIX):
            raise PermissionError('Source capability outside the reviewed project')
        return store.sign_url('GET', key, 86400)

    rock_images = {}
    assert str(rock_user_id).isdigit()
    for case, details in records.items():
        cached = details['image_cache']
        directory = cached['object_suffix'].split('/')[-2]
        file, = (WORK.parent / 'phase2a').glob('*/' + directory + '/producer_receipt.json')
        row = read(file)
        assert row['sha256'] == cached['sha256'] and row['image_id'] == cached['image_id']
        rock_images[case] = row['reference'].rsplit(':', 1)[0] + '@' + row['manifest_digest']
    nonces = {n: os.urandom(16).hex() for n in NAMES}
    keys = {n: prefix+n+'-envelope.json' for n in NAMES}
    cfg = {
        'operation': 'phase2c_probes_metered', 'hard_token_budget': 6000000, 'model_calls_allowed': True,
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
        'baseline_commit': BASELINE, 'hard_token_budget': 6_000_000, 'files': {
            p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob('*'))
            if p.is_file() and not p.name.startswith('private-') and p.name != 'source-manifest.json'
        },
    }
    write(bundle / 'source-manifest.json', manifest)
    write(RUN / 'plan.json', {**{k: template[k] for k in ('project', 'queue', 'gpu', 'cpu', 'memory_mb')},
                              'run_id': RUN.name, 'stage': '2C-P1/P2/P3', 'bucket': BUCKET, 'prefix': prefix,
                              'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz',
                              'envelope_keys': keys, 'nonces': nonces,
                              'expected_gate_hashes': {'p0': sha(P0), 'paid':sha(PAID)},
                              'source_manifest': manifest})


def gate(run, plan, test=True):
    assert __debug__ and run == RUN and plan == read(RUN/'plan.json')
    assert plan['prefix']==PREFIX_RUN and plan['bucket']==BUCKET and plan['run_id']==RUN.name
    assert plan['envelope_keys']=={n:PREFIX_RUN+n+'-envelope.json' for n in NAMES}
    assert plan['expected_gate_hashes']=={'p0':sha(P0),'paid':sha(PAID)}
    verify(P0,PAID)
    assert plan['source_manifest']==read(BUNDLE/'source-manifest.json')
    for name in CODE:
        assert sha(LOCAL/name)==sha(BUNDLE/name)
    if test:
        proof = read(RUN/'unit.json')
        assert proof['passed'] and proof['manifest_sha256']==sha(BUNDLE/'source-manifest.json')
        assert proof['private_config_sha256']==sha(BUNDLE/'private-offline.json')


def tests():
    plan = read(RUN/'plan.json')
    gate(RUN,plan,False)
    for name,digest in plan['source_manifest']['files'].items():
        assert sha(BUNDLE/name)==digest
    env = {'PATH':os.environ['PATH'],'PYTHONPATH':str(WORK/'local-schema')+os.pathsep+str(BUNDLE/'patched'),
           'TMPDIR':str(WORK)}
    cp = subprocess.run([sys.executable,'-B','-m','unittest','-v','test_paid'], cwd=BUNDLE,
                        capture_output=True, text=True, env=env,timeout=180)
    log = cp.stdout+cp.stderr
    (RUN/'unit.log').write_text(log)
    print(log)
    assert cp.returncode==0 and log.rstrip().endswith('OK') and log.count(' ... ok')>=18
    write(RUN/'unit.json',dict(passed=True, tests=log.count(' ... ok'), model_calls=0,
                               manifest_sha256=sha(BUNDLE/'source-manifest.json'),
                               private_config_sha256=sha(BUNDLE/'private-offline.json')))


def transfer(plan,state):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from ..phase2b_rev8_resume.history_layered import full_read
    sys.path.insert(0,str(BUNDLE))
    from envelopes import transport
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
        store.put_object(keys[name],raw)
        receipts[name]=hashlib.sha256(raw).hexdigest()
        _,body=full_read(dict(key=keys[name],bytes=len(raw),sha256=receipts[name]),True)
        assert body==raw
    write(RUN/'credential_handoff.json',dict(envelope_sha256=receipts,distinct_nonces=True))


def cleanup(plan):
    store=direct_store()
    for key in plan['envelope_keys'].values():
        if store.object_exists(key):
            store.delete_object(key)
        assert not store.object_exists(key)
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
        current=(platform, *(state.get(k) for k in ('step','model','dialog','item','model_api_calls',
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
            transfer(plan,state)
        time.sleep(3 if not received else 30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','tests','submit','watch','poll'))
    parser.add_argument('--api-config',type=Path)
    args=parser.parse_args()
    if args.action=='prepare':
        uid=next(x.partition('=')[2].strip() for x in (Path.home()/'.nebulactl/config.ini').read_text().splitlines()
                 if x.startswith('user_id='))
        prepare(args.api_config,uid)
        tests()
        return
    if args.action=='tests':
        return tests()
    plan=read(RUN/'plan.json')
    gate(RUN,plan)
    if args.action=='poll':
        control.poll(RUN,plan,show=True)
        return
    if args.action=='submit':
        control.passed_gates=gate
        control.submit(RUN,plan)
    watch(plan)


if __name__=='__main__':
    main()
