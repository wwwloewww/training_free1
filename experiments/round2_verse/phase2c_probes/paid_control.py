"""Prepare one serial P1–P3 worker after verified P0 admission."""

import argparse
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
from .history import BASELINE, NAME, PUBLIC, ROOT, WORK, read, sha, write
from .p0_control import LOCAL, SOURCE

RUN = WORK / 'paid-probes-v1'


def prepare(route_path, rock_user_id=None):
    approval = read(PUBLIC / 'p0_acceptance.json')
    if approval.get('paid_probes_authorized') is not True:
        raise PermissionError('P0 acceptance alone cannot authorize paid probes')
    assert approval['p0'] == 'passed' and not (WORK / 'STOP_LOSS.json').exists()
    assert read(PUBLIC / 'phase2c1_orchestrator_preflight.json')['rounds_completed'] == 6
    assert read(PUBLIC / 'rock_production_gate.json')['selected_swe_backend'] == approval['selected_swe_backend']
    route = read(route_path)
    assert route['provider'] == 'bailian' and route['credential']['type'] == 'macos_keychain'
    assert set(route['credential']) == {'type', 'service', 'account'}
    bundle = RUN / 'bundle'
    bundle.mkdir(parents=True, mode=0o700)
    template = copy_snapshot(REV12_WORK / 'verse-rev12-zero-v1', bundle)
    for name, digest in FROZEN.items():
        assert sha(bundle / name) == digest
    setup = bundle / 'setup_rootless.py'
    old_isolation = "'--isolation=chroot','--network=host','--pull=never'"
    assert setup.read_text().count(old_isolation) == 1
    setup.write_text(setup.read_text().replace(old_isolation, "'--isolation=oci','--network=none','--pull=never'"))
    for name in ('p0_rock.py', 'rock_api.py', 'rock_session.py', 'provider.py', 'probe_ledger.py',
                 'swe_probe.py', 'model_probes.py', 'paid_worker.py'):
        shutil.copyfile(LOCAL / name, bundle / name)
    shutil.copyfile(PUBLIC / 'p0_acceptance.json', bundle / 'p0_acceptance.json')
    shutil.copyfile(PUBLIC / 'native_request_bounds.json', bundle / 'native_request_bounds.json')
    spec = read(PUBLIC.parent / 'phase2c_0/cross_family_unlock_proposal.json')['cell_3b_coach']
    write(bundle / 'cell3b_spec.json', spec)
    src = (SOURCE / 'phase2c_0/worker.py').read_text()
    old_branch = "        elif operation == 'forensics_and_tests':"
    assert src.count(old_branch) == 1
    src = src.replace(old_branch, """        elif operation == 'phase2c_probes_metered':
            from paid_worker import run
            run(root, output, cfg, progress)
""" + old_branch)
    src = src.replace("assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0",
                      "assert cfg['model_calls_allowed'] is True and cfg['hard_token_budget'] == 5000000")
    src = src.replace("'phase': '2C-0'", "'phase': '2C-P1/P2/P3'")
    (bundle / 'worker.py').write_text(src)
    store = direct_store()
    prefix = PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    for name in ('status.json', 'results.tar.gz', 'credential-envelope.json'):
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
    use_rock = approval['selected_swe_backend'] == 'rock_sandbox'
    if use_rock:
        assert str(rock_user_id).isdigit()
        for case, details in records.items():
            cached = details['image_cache']
            directory = cached['object_suffix'].split('/')[-2]
            file, = (WORK.parent / 'phase2a').glob('*/' + directory + '/producer_receipt.json')
            row = read(file)
            assert row['sha256'] == cached['sha256'] and row['image_id'] == cached['image_id']
            rock_images[case] = row['reference'].rsplit(':', 1)[0] + '@' + row['manifest_digest']
    closure_nonce = os.urandom(16).hex()
    envelope_key = prefix + 'credential-envelope.json'
    cfg = {
        'operation': 'phase2c_probes_metered', 'hard_token_budget': 5000000, 'model_calls_allowed': True,
        'base_url': route['base_url'], 'nonce': closure_nonce, 'run_id': RUN.name,
        'swe_cases': cases, 'rock_images': rock_images, 'rock_user_id': rock_user_id,
        'status_put': store.sign_url('PUT', prefix + 'status.json', 86400, headers={'Content-Type': 'application/json'}),
        'results_put': store.sign_url('PUT', prefix + 'results.tar.gz', 86400,
                                      headers={'Content-Type': 'application/octet-stream'}),
        'envelope_get': store.sign_url('GET', envelope_key, 86400),
        'prepared_inputs_get': old_get(read(bundle / 'imo_input_restore_plan.json')['source_archive']['object_key']),
        'image_get': {} if use_rock else {case: old_get(PREFIX + row['image_cache']['object_suffix'])
                                          for case, row in records.items()},
        'record_archives_get': {row['record_archive']['object_key']: old_get(row['record_archive']['object_key'])
                                for row in records.values()},
    }
    for name, data in (('private-offline.json', cfg), ('private-transfer.json', sign_transfer(store, prefix))):
        path = bundle / name
        path.touch(mode=0o600, exist_ok=False)
        write(path, data)
    locator = RUN / 'credential-locator.private.json'
    locator.touch(mode=0o600, exist_ok=False)
    write(locator, route['credential'])
    manifest = {
        'baseline_commit': BASELINE, 'hard_token_budget': 5_000_000, 'files': {
            p.relative_to(bundle).as_posix(): sha(p) for p in sorted(bundle.rglob('*'))
            if p.is_file() and not p.name.startswith('private-')
        },
    }
    write(bundle / 'source-manifest.json', manifest)
    write(RUN / 'plan.json', {**{k: template[k] for k in ('project', 'queue', 'gpu', 'cpu', 'memory_mb')},
                              'run_id': RUN.name, 'stage': '2C-P1/P2/P3', 'bucket': BUCKET, 'prefix': prefix,
                              'status_key': prefix + 'status.json', 'results_key': prefix + 'results.tar.gz',
                              'envelope_key': envelope_key, 'nonce': closure_nonce,
                              'expected_gate_hashes': {'p0': sha(bundle / 'p0_acceptance.json')},
                              'source_manifest': manifest})


def transfer(plan, state):
    import base64
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from ..phase2b_rev8_resume.history_layered import full_read

    assert state['rock_nonce'] == plan['nonce']
    assert read(PUBLIC / 'p0_acceptance.json')['p0'] == 'passed'
    assert sha(PUBLIC / 'p0_acceptance.json') == plan['expected_gate_hashes']['p0']
    pem = state['rock_public_key'].encode()
    fingerprint = hashlib.sha256(pem).hexdigest()
    assert fingerprint == state['rock_public_sha256']
    key = serialization.load_pem_public_key(pem)
    assert isinstance(key, rsa.RSAPublicKey) and key.key_size == 3072

    def keychain(service, account):
        return subprocess.check_output(['/usr/bin/security', 'find-generic-password', '-s', service,
                                        '-a', account, '-w'], text=True, timeout=20).strip()

    loc = read(RUN / 'credential-locator.private.json')
    secrets = {'bailian': keychain(loc['service'], loc['account'])}
    if read(PUBLIC / 'p0_acceptance.json')['selected_swe_backend'] == 'rock_sandbox':
        secrets['rock'] = keychain('rock-my_project', os.environ['USER'])
    assert all(secrets.values())
    raw = json.dumps({'key': json.dumps(secrets, separators=(',', ':')), 'run_id': RUN.name,
                      'nonce': plan['nonce']}, separators=(',', ':')).encode()
    ciphertext = key.encrypt(raw, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                algorithm=hashes.SHA256(), label=None))
    del secrets, raw
    envelope = json.dumps({'public_key_sha256': fingerprint, 'run_id': RUN.name, 'nonce': plan['nonce'],
                           'ciphertext': base64.b64encode(ciphertext).decode()}).encode()
    store = direct_store()
    assert not store.object_exists(plan['envelope_key'])
    store.put_object(plan['envelope_key'], envelope)
    digest = hashlib.sha256(envelope).hexdigest()
    _, verify = full_read({'key': plan['envelope_key'], 'sha256': digest, 'bytes': len(envelope)}, True)
    assert verify == envelope
    write(RUN / 'credential_handoff.json', {'ciphertext_sha256': digest})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('prepare', 'submit', 'poll', 'handoff'))
    parser.add_argument('--api-config', type=Path)
    parser.add_argument('--rock-user-id')
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare(args.api_config, args.rock_user_id)
        return
    plan = read(RUN / 'plan.json')
    assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{RUN.name}/'
    assert plan['envelope_key'] == plan['prefix'] + 'credential-envelope.json'
    if args.action == 'submit':
        def gate(run, checked):
            assert run == RUN and checked == plan and not (WORK / 'STOP_LOSS.json').exists()
            assert sha(PUBLIC / 'p0_acceptance.json') == checked['expected_gate_hashes']['p0']
            assert read(PUBLIC / 'p0_acceptance.json')['p0'] == 'passed'
        control.passed_gates = gate
        control.submit(RUN, plan)
        return
    platform, state = control.poll(RUN, plan, show=True)
    if args.action == 'handoff':
        if platform == 'RUNNING' and state and state.get('step') == 'awaiting_rock_credential':
            if not (RUN / 'credential_handoff.json').exists():
                transfer(plan, state)
        if platform in control.TERMINAL or state and state.get('rock_credential_received'):
            store = direct_store()
            if store.object_exists(plan['envelope_key']):
                store.delete_object(plan['envelope_key'])
            assert not store.object_exists(plan['envelope_key'])
            write(RUN / 'credential_cleanup.json', {'encrypted_objects_remaining': 0})


if __name__ == '__main__':
    main()
