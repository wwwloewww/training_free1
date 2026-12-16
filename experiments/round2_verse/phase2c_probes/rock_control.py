"""Dispatch and hand off the ROCK-only credential to the P0 Nebula worker."""

import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import time
import uuid

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch import control
from ..phase2b_rev8_resume import history_layered
from ..phase2c_0.prefetch import direct_store
from .history import BASELINE, NAME, ORIGINAL, PUBLIC, WORK, read, sha, write
from .p0_control import LOCAL, SOURCE

RUN = WORK / 'p0-rock-gate-v4'


def prepare(user_id):
    assert str(user_id).isdigit()
    assert read(PUBLIC / 'historical_integrity.json')['status'] == 'passed'
    assert read(PUBLIC / 'oss_multipart_cleanup.json')['remaining_incomplete_uploads'] == 0
    original = read(PUBLIC.parent / 'phase2c_0/delivery_archive.json')
    assert original['sha256'] == ORIGINAL
    original['key'] = PREFIX + original['object_suffix']
    _, data = history_layered.full_read(original, True)
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:gz') as tar:
        rows = json.load(tar.extractfile('rock/cases.private.json'))
        cases = [{'image': rows[i]['image'],
                  'base_commit': json.load(tar.extractfile(f'rock/fixture-{i}.private.json'))['instance']['base_commit']}
                 for i in ('1', '2', '3')]
    bundle = RUN / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    for name in ('rock_api.py', 'rock_session.py', 'p0_rock.py'):
        shutil.copyfile(LOCAL / name, bundle / name)
    shutil.copyfile(SOURCE / 'evidence.py', bundle / 'evidence.py')
    package = bundle / 'phase2b_rev8_resume'
    package.mkdir()
    (package / '__init__.py').touch()
    shutil.copyfile(SOURCE / 'phase2b_rev8_resume/credential_envelope.py', package / 'credential_envelope.py')
    # Use the frozen observation truncation, copying the exact audited module.
    source = WORK.parent / 'phase2b_rev12/verse-rev12-zero-v1/bundle'
    shutil.copyfile(source / 'cluster.json', bundle / 'cluster.json')
    module = Path('patched/verse/runtime/swe_env.py')
    digest = read(source.parent / 'plan.json')['source_manifest']['files'][str(module)]
    assert sha(source / module) == digest
    (bundle / module).parent.mkdir(parents=True)
    shutil.copyfile(source / module, bundle / module)
    src = (SOURCE / 'phase2c_0/worker.py').read_text()
    anchor = "        elif operation == 'forensics_and_tests':"
    assert src.count(anchor) == 1
    src = src.replace(anchor, """        elif operation == 'phase2c_probes_rock':
            from p0_rock import run
            run(root, output, cfg, progress)
""" + anchor)
    src = src.replace("'phase': '2C-0'", "'phase': '2C-P0'").replace('    if sys.version_info < (3, 11):\n        import tomli\n        sys.modules[\'tomllib\'] = tomli\n', '')
    (bundle / 'worker.py').write_text(src)
    store = direct_store()
    prefix = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    nonce = uuid.uuid4().hex
    envelope_key = prefix + 'rock-credential-envelope.json'
    for name in ('status.json', 'results.tar.gz', 'rock-credential-envelope.json'):
        assert not store.object_exists(prefix + name)
    cfg = {'operation': 'phase2c_probes_rock', 'model_calls_allowed': False, 'hard_token_budget': 0,
           'nonce': nonce, 'run_id': RUN.name, 'rock_user_id': str(user_id),
           'envelope_get': store.sign_url('GET', envelope_key, 7200),
           'status_put': store.sign_url('PUT', prefix + 'status.json', 7200, headers={'Content-Type': 'application/json'}),
           'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 7200,
                                        headers={'Content-Type': 'application/octet-stream'})}
    for name, value in (('private-offline.json', cfg), ('private-rock-cases.json', cases)):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, value)
    manifest = {'baseline_commit': BASELINE, 'hard_token_budget': 0,
                'files': {p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob('*'))
                          if p.is_file() and not p.name.startswith('private-')}}
    write(bundle / 'source-manifest.json', manifest)
    write(RUN / 'plan.json', {'project': 'nebula_trial', 'queue': 'nebula_dev', 'cpu': 12, 'gpu': 0,
                             'memory_mb': 24576, 'run_id': RUN.name, 'stage': '2C-P0', 'bucket': BUCKET,
                             'prefix': prefix, 'status_key': prefix + 'status.json',
                             'results_key': prefix + 'results.tar.gz', 'envelope_key': envelope_key,
                             'nonce': nonce, 'model_calls_authorized': False, 'expected_gate_hashes': {},
                             'source_manifest': manifest})


def transfer(plan, state):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    assert state['rock_nonce'] == plan['nonce'] and time.time() - state['heartbeat_unix'] < 120
    public = state['rock_public_key'].encode()
    fingerprint = hashlib.sha256(public).hexdigest()
    assert fingerprint == state['rock_public_sha256']
    pubkey = serialization.load_pem_public_key(public)
    assert isinstance(pubkey, rsa.RSAPublicKey) and pubkey.key_size == 3072
    key = subprocess.check_output(['/usr/bin/security', 'find-generic-password', '-s', 'rock-my_project',
                                   '-a', os.environ['USER'], '-w'], timeout=15, text=True).strip()
    assert key
    plain = json.dumps({'key': key, 'run_id': RUN.name, 'nonce': plan['nonce']}).encode()
    payload = json.dumps({'run_id': RUN.name, 'nonce': plan['nonce'], 'public_key_sha256': fingerprint,
                          'ciphertext': base64.b64encode(pubkey.encrypt(
                              plain, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                  algorithm=hashes.SHA256(), label=None))).decode()}).encode()
    del key, plain
    store = direct_store()
    assert not store.object_exists(plan['envelope_key'])
    store.put_object(plan['envelope_key'], payload)
    digest = hashlib.sha256(payload).hexdigest()
    _, verified = history_layered.full_read({'key': plan['envelope_key'], 'bytes': len(payload), 'sha256': digest}, True)
    assert verified == payload
    write(RUN / 'handoff.json', {'ciphertext_sha256': digest, 'sent': True})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('prepare', 'submit', 'poll', 'handoff'))
    parser.add_argument('--rock-user-id')
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.rock_user_id)
        return
    plan = read(RUN / 'plan.json')
    assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    assert plan['envelope_key'] == plan['prefix'] + 'rock-credential-envelope.json'
    if args.action == 'submit':
        def guard(run, checked):
            assert run == RUN and checked == plan and not plan['model_calls_authorized']
            assert not read(run / 'bundle/private-offline.json')['model_calls_allowed']
        control.passed_gates = guard
        control.submit(RUN, plan)
        return
    platform, state = control.poll(RUN, plan, show=True)
    if args.action == 'handoff':
        if platform == 'RUNNING' and state and state.get('step') == 'awaiting_rock_credential':
            if not (RUN / 'handoff.json').exists():
                transfer(plan, state)
        if platform in control.TERMINAL or state and state.get('rock_credential_received'):
            store = direct_store()
            if store.object_exists(plan['envelope_key']):
                store.delete_object(plan['envelope_key'])
            assert not store.object_exists(plan['envelope_key'])
            write(RUN / 'handoff_cleanup.json', {'encrypted_objects_remaining': 0})


if __name__ == '__main__':
    main()
