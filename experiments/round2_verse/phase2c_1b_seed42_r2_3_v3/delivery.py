"""Private nested delivery with CLI verification before scoped cleanup."""
from .collect import *
from ..phase2c_p3_rock_hardening_v14.deliver import public_value
from ..phase2c_1b_seed42_r2_3_v2.checkpoints import inspect
import gzip
KEY=SCOPE+'delivery/evidence.tar.gz'

def check_summary(p):
    if p.name!='resume_manifest.json':return public_check(p)
    x=read(p)
    for r in x['checkpoints']:
        assert r['uri'] in ['oss://'+BUCKET+'/'+round_key(k) for k in LABELS]
        del r['uri']
    public_value(x)

def verify_all(proof):
    row=dict(proof,key=KEY,layout='delivery',kind=NAME)
    _,payload=full_read(row,True)
    assert members(payload,row)==row['members']
    with tarfile.open(fileobj=io.BytesIO(payload)) as t:
        raw=t.extractfile('worker/results.tar.gz').read()
        assert digest(raw)==row['worker_sha256']
        assert members(raw,dict(row,layout='output',members=row['worker_members']))==row['worker_members']
        for x in row['nested_checkpoints']:
            data=t.extractfile(x['label']+'/evidence.tar.gz').read()
            assert digest(data)==x['sha256'] and inspect(data)==x['members']

def archive():
    gate()
    assert read(PUBLIC/'historical_integrity.json')['verified_after_execution']
    assert read(PUBLIC/'final_process_shutdown.json')['remaining_active_instances']==0
    tests('postrun')
    unit={k:read(WORK/(k+'.json')) for k in ('offline','bundled','postrun')}
    entries={}
    for k,r in unit.items():
        data=(WORK/(k+'.log')).read_bytes()
        assert digest(data)==r['log_sha256'] and r['model_api_calls']==r['api_tokens']==0
        entries['tests/'+k+'.log']=data
    unit['cloud']=read(PUBLIC/'cloud_tests.json')
    entries['tests/cloud.log']=(WORK/'cloud.log').read_bytes()
    assert digest(entries['tests/cloud.log'])==unit['cloud']['log_sha256']
    write(PUBLIC/'unit_evidence.json',unit)
    for p in PUBLIC.glob('*.json'):
        if p.name=='delivery_archive.json':continue
        check_summary(p)
        entries['public/'+p.name]=p.read_bytes()
    for p in LOCAL.glob('*.py'):entries['controller/'+p.name]=p.read_bytes()
    for n,sha in manifest().items():
        data=(BUNDLE/n).read_bytes()
        assert not n.startswith('private-') and digest(data)==sha
        entries['submitted/'+n]=data
    for n in ('intent.json','handoff.json','cleanup.json','platform.json','task.json','bundle/source-manifest.json'):
        if (RUN/n).exists():entries['control/'+n]=(RUN/n).read_bytes()
    for n,d in entries.items():
        if n in ('submitted/phase2b_rev8_resume/archive_delivery.py','submitted/phase2b_rev8_resume/test_rev8.py'):
            assert d==(SNAP/n.removeprefix('submitted/')).read_bytes()
            d=d.replace(b'Signature='+b'secret',b'fixture')
        assert not SECRET.search(d) and not CREDENTIAL.search(d),n
    raw,w=worker()
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for item in t:
            if not item.isfile():continue
            b=t.extractfile(item).read()
            if b'-----BEGIN PRIVATE KEY' in b or b'OSSAccessKeyId=' in b or b'x-oss-signature=' in b:
                raise PermissionError('Private transport material cannot be archived')
    entries['worker/results.tar.gz']=raw
    cumulative=WORK/'tools/g_0_to_3.diff'
    if cumulative.exists():
        data=cumulative.read_bytes()
        assert digest(data)==read(PUBLIC/'seed42_r2_3_summary.json')['cumulative_diff']['diff_sha256']
        entries['private/g_0_to_3.diff']=data
    nested=[]
    for label in LABELS:
        p=RUN/(label+'.json')
        if not p.exists():break
        point=read(p)
        _,raw=full_read(dict(point,key=round_key(label)),True)
        assert inspect(raw)==point['members']
        entries[label+'/evidence.tar.gz']=raw
        nested.append(point)
    for point in RUN.glob('s[0-9][0-9][0-9].json'):
        entries['grade-acks/'+point.name]=point.read_bytes()
    idx={n:dict(sha256=digest(d),bytes=len(d)) for n,d in entries.items()}
    entries['MEMBER_SHA256.json']=json.dumps(idx,sort_keys=True).encode()
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w:gz') as t:
        for n,d in sorted(entries.items()):
            m=tarfile.TarInfo(n)
            m.size=len(d)
            t.addfile(m,io.BytesIO(d))
    payload=buffer.getvalue()
    proof=dict(object_suffix=KEY[len(PREFIX):],sha256=digest(payload),bytes=len(payload),members=len(idx),
        worker_sha256=w['sha256'],worker_members=w['members'],nested_checkpoints=nested)
    s=store()
    assert not s.object_exists(KEY)
    write(WORK/'upload.json',proof)
    s.put_object(KEY,payload,headers={'x-oss-forbid-overwrite':'true'})
    confirm()

def confirm():
    proof=read(WORK/'upload.json')
    verify_all(proof)
    write(PUBLIC/'delivery_archive.json',dict(proof,oss_cli_full_readback_verified=True,
          all_member_sha256_verified=True,nested_worker_members_verified=True))
    print(proof,flush=True)
