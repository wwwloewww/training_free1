"""Make one immutable OSS delivery and clean only this paid working tree."""
import gzip
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

if __package__:
    from infra.oss import PREFIX
    from ..phase2b_rev8_resume.history_layered import full_read, members
    from ..phase2c_0.prefetch import direct_store
    from .collect import REPORTS, digest, worker
    from .history import NAME, ROOT, PUBLIC, RUN, RUNS, WORK, read, sha, write
    from .control import BUNDLE, audit_submission, required_tests, offline_proof
    from .policy import BASELINE

    SUFFIX = f'round2_verse/{NAME}/delivery/evidence.tar.gz'
    REPORT = PUBLIC / 'PHASE2C_P3_HARDENING_V14_REPORT.md'

CREDENTIAL = re.compile(rb'(?<![A-Za-z])sk-[A-Za-z0-9_-]{16,}|LTAI[A-Za-z0-9]{16,}|'
                        rb'(?:OSSAccessKeyId|SecurityToken|x-oss-signature|Signature)=[A-Za-z0-9%+/]')
SECRET = re.compile(rb'(?:t-[0-9a-f]{16}\b|-----BEGIN (?:RSA )?PRIVATE KEY-----|Bearer [A-Za-z0-9_.-]{16,})')
PRIVATE_FIELDS={'messages','raw','problem','solution','test_patch','model_patch','problem_statement',
                'predictions','api_key','credential','request','response','task_id_private','instance_id',
                'stdout','stderr','transcript','answer','private_key','student_answer','grading_guidelines'}


PRIVATE_FIELDS.update({'case_id', 'sandbox_id', 'sandboxId', 'image', 'key', 'prompt', 'transcript',
                       'secret', 'capability', 'nonce', 'pem', 'reasoning_content', 'patch', 'test_cases'})


def public_value(value):
    if isinstance(value, dict):
        assert not set(value).intersection(PRIVATE_FIELDS)
        for key, item in value.items():
            public_value(key)
            public_value(item)
    elif isinstance(value, list):
        for item in value:
            public_value(item)
    elif isinstance(value, str):
        assert len(value) <= 180 and '://' not in value and '\n' not in value and '\r' not in value
        assert not CREDENTIAL.search(value.encode()) and not SECRET.search(value.encode())


def public_check(path):
    assert not path.is_symlink() and path.is_file() and path.suffix in ('.json', '.md')
    data = path.read_bytes()
    assert not CREDENTIAL.search(data) and not SECRET.search(data)
    if path.suffix == '.json':
        public_value(json.loads(data))


def packaging_regression():
    """Rebuild a fixture under the restrictive mask without submitting it."""
    import os
    env = dict(PATH=os.environ['PATH'], PYTHONPATH=str(WORK/'local-schema'), TMPDIR=str(WORK),
               V14_SQLITE326=str(WORK/'local-schema/libsqlite326.dylib'))
    result = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-v', __package__ + '.test_hardening'],
                            cwd=ROOT, env=env, umask=0o077, capture_output=True, timeout=180, check=True)
    log = result.stdout + result.stderr
    count = len(required_tests())
    assert log.rstrip().endswith(b'OK') and f'Ran {count} tests in '.encode() in log
    assert log.count(b' ... ok') == count
    assert not CREDENTIAL.search(log) and not SECRET.search(log)
    return log


def archive():
    audit_submission()
    integrity=read(PUBLIC/'historical_integrity.json')
    final=read(PUBLIC/'final_process_shutdown.json')
    assert integrity['status'] == 'passed' and integrity['after_execution'] is True and integrity['baseline_commit']==BASELINE
    assert final['terminal'] and final['remaining_rock_instances']==final['remaining_encrypted_objects']==0
    raw=worker()
    assert digest(raw)==final['verified_worker_sha256']
    assert all(not direct_store().object_exists(k) for k in read(RUN/'plan.json')['envelope_keys'].values())
    entries={'worker/worker-evidence.tar.gz':raw,'audit/baseline.private.json':(WORK/'baseline.private.json').read_bytes()}
    entries['controller/postrun-offline.log'] = packaging_regression()
    entries['controller/pytest.log'] = (WORK/'local-schema/pytest.log').read_bytes()
    offline = offline_proof()
    assert digest(entries['controller/pytest.log']) == offline['sha256']
    handoff = ('credential_handoff.json',) if final['both_received'] else ()
    for name in ('task.json','unit.log','unit.json','platform-check.json','cli_verified_receipt.json',
                 'submit.intent.json','submission.log',*handoff,'credential_cleanup.json','latest-status.json'):
        data=(RUN/name).read_bytes()
        assert not CREDENTIAL.search(data) and not SECRET.search(data), name
        entries['controller/'+name]=data
    for prior in RUNS[:RUNS.index(RUN)]:
        for name in ('task.json','unit.log','unit.json','platform-check.json','preentry.json',
                     'bundle/source-manifest.json','bundle/control.py','bundle/test_hardening.py','bundle/deliver.py',
                     'submit.intent.json','submission.log','credential_cleanup.json'):
            data = (prior/name).read_bytes()
            assert not CREDENTIAL.search(data) and not SECRET.search(data)
            entries['preentry/' + prior.name + '/' + name] = data
        prior_checks = [dict(command=r['command'], unix=r['unix'], sha256=digest(r['output'].encode()))
                        for r in read(prior / 'resource-query.private.json')]
        entries['preentry/' + prior.name + '/resource_checks.json'] = json.dumps(prior_checks).encode()
    entries['submitted/source-manifest.json'] = (BUNDLE/'source-manifest.json').read_bytes()
    # Queue output includes unrelated jobs. Archive only checks, timings and hashes.
    checks=[dict(command=r['command'],unix=r['unix'],sha256=digest(r['output'].encode()))
            for r in read(RUN/'resource-query.private.json')]
    entries['controller/resource_checks.json']=json.dumps(checks).encode()
    extra = () if final['both_received'] else ('setup_failure.json',)
    for name in ('authorization.json', 'request_bound_calibration.json', 'kimi_request_bounds.json', 'kimi_contract_preflight.json', *extra, *REPORTS,'token_summary.json','historical_integrity.json',
                 'final_process_shutdown.json','cross_family_final_roster.json'):
        public_check(PUBLIC/name)
        entries['light_results/'+name]=(PUBLIC/name).read_bytes()
    for path in sorted(Path(__file__).parent.rglob('*.py')):
        entries['controller/code/'+path.relative_to(Path(__file__).parent).as_posix()]=path.read_bytes()
    for name, expected in read(BUNDLE/'source-manifest.json')['files'].items():
        assert sha(BUNDLE/name)==expected and not name.startswith('private-')
        entries['submitted/'+name]=(BUNDLE/name).read_bytes()
    index={n:dict(sha256=digest(v),bytes=len(v)) for n,v in entries.items()}
    entries['MEMBER_SHA256.json']=json.dumps(index,sort_keys=True).encode()
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w') as t:
        for name,data in sorted(entries.items()):
            info=tarfile.TarInfo(name)
            info.size=len(data)
            t.addfile(info,io.BytesIO(data))
    payload=gzip.compress(stream.getvalue(),mtime=0)
    row=dict(key=PREFIX+SUFFIX,kind=NAME,layout='delivery',bytes=len(payload),
             sha256=digest(payload),members=len(index))
    assert members(payload,row)==row['members']
    store=direct_store()
    if not store.object_exists(row['key']):
        store.put_object(row['key'],payload,headers={'x-oss-forbid-overwrite':'true'})
    verified,body=full_read(row,True)
    assert body==payload and members(body,row)==row['members']
    with tarfile.open(fileobj=io.BytesIO(body)) as t:
        nested=t.extractfile('worker/worker-evidence.tar.gz').read()
    proof=read(RUN/'cli_verified_receipt.json')
    assert digest(nested)==proof['sha256'] and members(nested,proof)==proof['members']
    receipt=dict(object_suffix=SUFFIX,sha256=verified,bytes=len(body),members=row['members'],
                 worker_sha256=digest(nested),worker_members=proof['members'],
                 oss_cli_full_readback_verified=True,all_member_sha256_verified=True,
                 nested_worker_members_verified=True,offline_tests_passed=offline['tests'],
                 bundled_tests_passed=read(RUN/'unit.json')['tests'],
                 postrun_offline_tests_passed=len(required_tests()),postrun_model_calls=0)
    write(PUBLIC/'delivery_archive.json',receipt)
    print(receipt,flush=True)
    return receipt


def cleanup(receipt):
    assert receipt==read(PUBLIC/'delivery_archive.json') and receipt['all_member_sha256_verified']
    # Transfer only reads the two pre-existing services. Check the run names
    # without requesting any password or changing unrelated Keychain items.
    for service in [NAME, *(run.name for run in RUNS)]:
        check = subprocess.run(['/usr/bin/security', 'find-generic-password', '-s', service],
                               capture_output=True, timeout=20)
        assert check.returncode == 44, 'Expected errSecItemNotFound for the run service'
    assert WORK.resolve()==ROOT/'work/round2_verse/phase2c_p3_rock_hardening_v14' and not WORK.is_symlink()
    assert {p.name for p in WORK.iterdir()} <= {'baseline.private.json','local-schema','ossl',*(p.name for p in RUNS[:RUNS.index(RUN)+1])}
    for path in WORK.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    assert not list(WORK.iterdir())
    shutdown = PUBLIC / 'final_process_shutdown.json'
    # Preserve the hash of the archived shutdown receipt before adding local verification.
    write(shutdown, dict(read(shutdown), archived_shutdown_sha256=sha(shutdown),
                         remaining_work_files=0, remaining_keychain_items=0))
    public_check(shutdown)
    write(PUBLIC/'local_storage_cleanup.json',dict(verified_delivery_sha256=receipt['sha256'],
          work_directory='work/round2_verse/phase2c_p3_rock_hardening_v14/',remaining_files=0,
          local_temporary_copies_removed=True,cleanup_after_cli_member_verification=True))


if __name__=='__main__':
    cleanup(archive())
