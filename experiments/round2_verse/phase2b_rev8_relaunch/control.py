"""Submit and monitor only this continuation's metered stages."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time

from infra.oss import BUCKET, PREFIX, bucket
from ..phase2b_rev8_resume.approved_policy_candidate.gate_policy import authorize_provider
from .prepare_gate import NAME, PUBLIC, WORK, read, sha, write

ENV = {k: v for k, v in os.environ.items() if k.upper() not in ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY')}
TERMINAL = {'SUCCESS', 'FAILED', 'KILLED', 'STOPPED', 'CANCELED', 'CANCELLED'}


def cli(args, timeout=90):
    return subprocess.run(args, env=ENV, capture_output=True, text=True, timeout=timeout)


def passed_gates(run, plan):
    assert not (WORK / 'STOP_LOSS.json').exists()
    expected = plan['expected_gate_hashes']
    return authorize_provider(run / 'bundle/phase2b_rev8_resume/config.json', plan['stage'],
                              {k: run / 'bundle/gates' / f'{k}.json' for k in expected}, expected)


def submit(run, plan):
    passed_gates(run, plan)
    assert (plan['project'], plan['queue'], plan['cpu'], plan['gpu'], plan['memory_mb']) == (
        'nebula_trial', 'nebula_dev', 12, 0, 24576)
    for name, digest in plan['source_manifest']['files'].items():
        assert sha(run / 'bundle' / name) == digest
    assert not (run / 'task.json').exists() and not (run / 'submit.intent.json').exists()
    checks = []
    for command in (['queue', 'list'], ['queue', 'show_quota'],
                    ['queue', 'jobs', '--queue', plan['queue'], '--status', 'RUNNING,QUEUING']):
        args = ['nebula-cli', *command, '--project', plan['project']]
        response = cli(args)
        assert response.returncode == 0, 'Live resource query failed before submission'
        if command[1] == 'list':
            assert plan['queue'] in response.stdout
        checks.append({'command': args[1:], 'unix': time.time(), 'output': response.stdout})
    resources = run / 'resource-query.private.json'
    resources.touch(mode=0o600, exist_ok=False)
    write(resources, checks)
    write(run / 'submit.intent.json', {'stage': plan['stage'], 'gate_SHA': plan['expected_gate_hashes'],
                                      'unix': time.time(), 'cpu': 12, 'gpu': 0})
    result = cli(['nebula-cli', 'run', 'mdl', '--nebula_project', plan['project'], '--queue', plan['queue'],
                  '--nebula_work_dir', str((run / 'bundle').resolve()), '--worker_count', '1', '--worker_cpu', '12',
                  '--worker_gpu', '0', '--worker_memory', '24576', '--algo_name', 'pytorch260', '--entry', 'worker.py',
                  '--job_name', 'trainingfree1-' + plan['run_id'], '--max_failover_times', '0'], timeout=240)
    logs = result.stdout + '\n' + result.stderr
    (run / 'submission.log').write_text(logs)
    ids = set(re.findall(r'\b[0-9a-f]{32}\b', re.sub(r'\x1b\[[0-9;]*m', '', logs)))
    if len(ids) != 1:
        raise RuntimeError('Submission not confirmed. Reconcile the existing submission intent before any other submit.')
    task_id = ids.pop()
    write(run / 'task.json', {'task_id': task_id, 'run_id': plan['run_id'], 'submitted_unix': time.time()})
    print(json.dumps({'task_id': task_id, 'stage': plan['stage'], 'submit_exit': result.returncode}))


def poll(run, plan, *, show):
    task = read(run / 'task.json')
    check = cli(['nebula-cli', 'task', 'get', task['task_id']], timeout=75)
    clean = re.sub(r'\x1b\[[0-9;]*m', '', check.stdout)
    match = re.search(r'^\s*Status\s+(\S+)', clean, re.MULTILINE)
    platform = match.group(1) if check.returncode == 0 and match else 'unavailable'
    proof = {'task_id': task['task_id'], 'status': platform, 'checked_unix': time.time(), 'exit_code': check.returncode}
    write(run / 'platform-check.json', proof)
    result = cli(['/usr/local/bin/ossutil', 'cat', 'oss://' + BUCKET + '/' + plan['status_key'],
                  '--connect-timeout', '10', '--read-timeout', '30'], timeout=75)
    state = None
    if result.returncode == 0:
        state, _ = json.JSONDecoder().raw_decode(result.stdout.lstrip())
        write(run / 'latest-status.json', state)
    if show:
        safe_fields = ('status', 'terminal', 'exit_code', 'phase', 'domain', 'completed_questions',
                       'total_questions', 'model_credentials_received', 'rev8_model_api_calls',
                       'rev8_api_tokens', 'charged_tokens', 'revision_unknown_requests', 'error_type')
        report = {k: state[k] for k in safe_fields if state and k in state}
        print(json.dumps({'platform': proof, 'worker': report}))
    return platform, state


def handoff(run, plan):
    passed_gates(run, plan)
    platform, state = poll(run, plan, show=False)
    assert platform == 'RUNNING' and state and state['status'] == 'awaiting_encrypted_credential'
    assert not state['model_credentials_received'] and time.time() - state['heartbeat_unix'] < 120
    assert state['credential_nonce'] == plan['credential_nonce']
    path = run / 'credential-handoff-receipt.json'
    assert not path.exists()
    public_bytes = state['ephemeral_public_key'].encode()
    assert hashlib.sha256(public_bytes).hexdigest() == state['public_key_sha256']
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    public_key = serialization.load_pem_public_key(public_bytes)
    assert isinstance(public_key, rsa.RSAPublicKey) and public_key.key_size == 3072
    locator = read(run / 'credential-locator.json')['credential']
    store = bucket()
    object_key, receipt_key = envelope_keys(plan)
    assert not store.object_exists(object_key) and not store.object_exists(receipt_key)
    secret = cli(['/usr/bin/security', 'find-generic-password', '-s', locator['service'], '-a', locator['account'], '-w'], timeout=30)
    if secret.returncode or not secret.stdout.strip():
        raise RuntimeError('Configured Bailian project credential unavailable in Keychain')
    plaintext = json.dumps({'key': secret.stdout.strip(), 'run_id': plan['run_id'], 'nonce': plan['credential_nonce']},
                           separators=(',', ':')).encode()
    encrypted = public_key.encrypt(plaintext, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()),
                                                          algorithm=hashes.SHA256(), label=None))
    del plaintext, secret
    raw = json.dumps({'schema': 'verse-phase2b-rev8-resume-key-envelope/v1', 'public_key_sha256': state['public_key_sha256'],
                      'run_id': plan['run_id'], 'nonce': plan['credential_nonce'],
                      'ciphertext': base64.b64encode(encrypted).decode()}, separators=(',', ':')).encode()
    store.put_object(object_key, raw)
    check = subprocess.run(['/usr/local/bin/ossutil', 'cat', 'oss://' + BUCKET + '/' + object_key],
                           env=ENV, capture_output=True, timeout=90, check=True)
    footer = check.stdout[len(raw):]
    assert check.stdout[:len(raw)] == raw and (not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*', footer))
    ack = {'sha256': hashlib.sha256(raw).hexdigest(), 'CLI_full_byte_readback_verified': True,
           'verified_unix': time.time()}
    store.put_object(receipt_key, json.dumps(ack).encode())
    write(path, {'task_id': read(run / 'task.json')['task_id'], 'ciphertext_SHA256': ack['sha256'],
                 'encrypted_object_CLI_verified': True, 'encrypted_control_objects_deleted': False,
                 'plaintext_written_to_disk': False, 'unix': time.time()})
    acceptance = read(PUBLIC / 'phase2b_acceptance.json')
    acceptance['model_API_key_read'] = True
    acceptance['substage_status'][plan['stage']] = 'running'
    write(PUBLIC / 'phase2b_acceptance.json', acceptance)
    print('Encrypted credential handed to the single gated worker and byte-verified via OSS CLI.')


def envelope_keys(plan):
    names = ('credential-envelope.json', 'credential-envelope-CLI.json')
    keys = (plan['credential_envelope_key'], plan['credential_envelope_receipt_key'])
    assert keys == tuple(plan['prefix'] + n for n in names)
    return keys


def cleanup(run, plan):
    platform, state = poll(run, plan, show=False)
    assert platform in TERMINAL or (state and state['model_credentials_received'])
    store = bucket()
    for object_key in envelope_keys(plan):
        if store.object_exists(object_key):
            store.delete_object(object_key)
        assert not store.object_exists(object_key)
    file = run / 'credential-handoff-receipt.json'
    prior = read(file) if file.exists() else {}
    prior.update(encrypted_control_objects_deleted=True, cleanup_unix=time.time())
    write(file, prior)
    print('Verified temporary encrypted handoff objects removed.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('submit', 'poll', 'handoff', 'cleanup'))
    parser.add_argument('--run-dir', type=Path, required=True)
    args = parser.parse_args()
    run = args.run_dir.resolve()
    assert run.parent == WORK.resolve()
    plan = read(run / 'plan.json')
    assert plan['prefix'] == PREFIX + f'round2_verse/{NAME}/{run.name}/'
    assert plan['status_key'] == plan['prefix'] + 'status.json' and plan['bucket'] == BUCKET
    if args.action == 'poll':
        poll(run, plan, show=True)
    else:
        assert plan['stage'] in ('2B-2', '2B-3')
        {'submit': submit, 'handoff': handoff, 'cleanup': cleanup}[args.action](run, plan)


if __name__ == '__main__':
    main()
