"""Make one immutable OSS delivery and clean only this paid working tree."""
import gzip
import io
import json
from pathlib import Path
import re
import shutil
import tarfile

from infra.oss import PREFIX
from ..phase2b_rev8_relaunch.deliver import CREDENTIAL
from ..phase2b_rev8_resume.history_layered import full_read, members
from ..phase2c_0.prefetch import direct_store
from .collect import REPORTS, digest, worker
from .history import NAME, ROOT, PUBLIC, RUN, WORK, read, sha, write
from .paid_control import BUNDLE, gate
from .policy import BASELINE

SUFFIX = f'round2_verse/{NAME}/delivery/evidence.tar.gz'
REPORT = PUBLIC/'PHASE2C_PROBES_PAID_REPORT.md'
SECRET = re.compile(rb'(?:t-[0-9a-f]{16}\b|-----BEGIN (?:RSA )?PRIVATE KEY-----|Bearer [A-Za-z0-9_.-]{16,})')
PRIVATE_FIELDS={'messages','raw','problem','solution','test_patch','model_patch','problem_statement',
                'predictions','api_key','credential','request','response','task_id_private','instance_id',
                'stdout','stderr','transcript','answer','private_key','student_answer','grading_guidelines'}


def public_check(path):
    data=path.read_bytes()
    assert not CREDENTIAL.search(data) and not SECRET.search(data)
    def inspect(value):
        if isinstance(value,dict):
            assert not set(value).intersection(PRIVATE_FIELDS)
            for v in value.values():
                inspect(v)
        elif isinstance(value,list):
            for v in value:
                inspect(v)
        elif isinstance(value,str):
            assert len(value)<=180 and '://' not in value and '\n' not in value
    if path.suffix=='.json':
        inspect(json.loads(data))


def archive():
    gate(RUN,read(RUN/'plan.json'))
    integrity=read(PUBLIC/'historical_integrity.json')
    final=read(PUBLIC/'final_process_shutdown.json')
    assert integrity['after_execution'] and integrity['baseline_commit']==BASELINE
    assert final['terminal'] and final['remaining_rock_instances']==final['remaining_encrypted_objects']==0
    raw=worker()
    assert digest(raw)==final['verified_worker_sha256']
    assert all(not direct_store().object_exists(k) for k in read(RUN/'plan.json')['envelope_keys'].values())
    entries={'worker/worker-evidence.tar.gz':raw,'audit/baseline.private.json':(WORK/'baseline.private.json').read_bytes()}
    for name in ('task.json','unit.log','unit.json','platform-check.json','cli_verified_receipt.json',
                 'submit.intent.json','submission.log','credential_handoff.json','credential_cleanup.json','latest-status.json'):
        data=(RUN/name).read_bytes()
        assert not CREDENTIAL.search(data) and not SECRET.search(data), name
        entries['controller/'+name]=data
    # Queue output includes unrelated jobs. Archive only checks, timings and hashes.
    checks=[dict(command=r['command'],unix=r['unix'],sha256=digest(r['output'].encode()))
            for r in read(RUN/'resource-query.private.json')]
    entries['controller/resource_checks.json']=json.dumps(checks).encode()
    for name in ('paid_authorization.json', *REPORTS,'token_summary.json','historical_integrity.json',
                 'final_process_shutdown.json','cross_family_admission_recommendations.json'):
        public_check(PUBLIC/name)
        entries['light_results/'+name]=(PUBLIC/name).read_bytes()
    for path in sorted(Path(__file__).parent.glob('*.py')):
        entries['controller/code/'+path.name]=path.read_bytes()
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
                 nested_worker_members_verified=True,offline_tests_passed=read(RUN/'unit.json')['tests'])
    write(PUBLIC/'delivery_archive.json',receipt)
    print(receipt,flush=True)
    return receipt


def cleanup(receipt):
    assert receipt==read(PUBLIC/'delivery_archive.json') and receipt['all_member_sha256_verified']
    assert WORK.resolve()==ROOT/'work/round2_verse/phase2c_probes_paid' and not WORK.is_symlink()
    assert {p.name for p in WORK.iterdir()} <= {'baseline.private.json','local-schema',RUN.name,'ossl'}
    for path in WORK.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    assert not list(WORK.iterdir())
    write(PUBLIC/'local_storage_cleanup.json',dict(verified_delivery_sha256=receipt['sha256'],
          work_directory='work/round2_verse/phase2c_probes_paid/',remaining_files=0,
          local_temporary_copies_removed=True,cleanup_after_cli_member_verification=True))


if __name__=='__main__':
    cleanup(archive())
