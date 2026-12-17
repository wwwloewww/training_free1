"""Exact Git, split and OSS lineage, including both layers of the v14 delivery."""
from concurrent.futures import ThreadPoolExecutor
import io
import re
import subprocess
import tarfile
from .policy import *
from infra.oss import PREFIX, BUCKET
from ..phase2b_rev8_resume.history_layered import full_read, members, canonical
from ..phase2b_rev8_relaunch.history import listing
from ..phase2c_p3_rock_hardening_v14 import policy as prev
from ..phase2c_p3_rock_hardening_v14.history import MEMOS
from ..phase2c_probes.orchestrator import freeze_source_split

LOCAL = Path(__file__).resolve().parent
ROOT = LOCAL.parents[2]
PUBLIC = ROOT/'results/round2_verse'/NAME
WORK = ROOT/'work/round2_verse'/NAME
SNAP = WORK.parent/'phase2b_rev12/verse-rev12-zero-v1/bundle'
P0 = PUBLIC.parent/'phase2c_probes'
SCOPE = PREFIX+'round2_verse/'+NAME+'/'
V14 = PUBLIC.parent/prev.NAME


def scope():
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=ROOT)
    assert git('rev-parse','HEAD').decode().strip()==BASELINE
    names=set(git('ls-files','--others','--exclude-standard','-z').decode().split('\0'))
    for f,h in MEMOS.items():
        assert f in names and not (ROOT/f).is_symlink() and digest((ROOT/f).read_bytes())==h
        names.remove(f)
    for opts in ([],['--cached']):
        names.update(git('diff',*opts,'--name-only','--no-renames','-z',BASELINE).decode().split('\0'))
    for f in names-{'','LOG.md'}:
        assert f.startswith(tuple(str(p.relative_to(ROOT))+'/' for p in (LOCAL,PUBLIC))), f
    assert (ROOT/'LOG.md').read_bytes().startswith(git('show',BASELINE+':LOG.md'))
    assert git('show',':LOG.md').startswith(git('show',BASELINE+':LOG.md'))
    return len(git('ls-tree','-r','--name-only',BASELINE).splitlines())


def plan():
    path=PUBLIC.parent/'phase2a_preflight/compatibility_freeze.json'
    assert digest(path.read_bytes())==SOURCE
    rows=read(path)['rows']
    split=freeze_source_split(rows)
    assert digest((json.dumps(split,indent=2)+'\n').encode())==SPLIT
    receipt=read(P0/'source_split_freeze.json')
    assert receipt['private_split_sha256']==SPLIT and receipt['source_manifest_sha256']==SOURCE
    catalog=SNAP/'swe_source_plan.json'
    assert digest(catalog.read_bytes())=='6061cf4cd5677c272a3d5b6bf9ee38925f4488bcc412303a2012a124396501c2'
    cases=read(catalog)['cases']
    ids={r['instance_id']:r['case_id'] for r in rows if r['domain']=='swe' and r['case_id'] in cases}
    groups=[('train',int(seed),v) for seed,v in split['seeds'].items()]
    groups.extend([('shared_validation',None,split['validation']),('final_validation',None,split['final_validation'])])
    out=[]
    for role,seed,names in groups:
        for slot,n in enumerate(names):
            case=ids[n]
            item=cases[case]
            assert item['role']==('train' if seed else 'val')
            image=item['image_cache']
            folder=image['object_suffix'].split('/')[-2]
            assert re.fullmatch('[a-f0-9]{64}',folder)
            source,=(WORK.parent/'phase2a').glob('*/'+folder+'/producer_receipt.json')
            cached=read(source)
            assert all(cached[k]==image[k] for k in ('sha256','image_id'))
            ref=cached['reference'].rsplit(':',1)[0]+'@'+cached['manifest_digest']
            assert re.fullmatch(r'[^@\s]+@sha256:[a-f0-9]{64}',ref)
            out.append(dict(case=case,role=role,seed=seed,slot=slot,image=ref,
                            record=item['record_archive'],canonical=item['source_record_canonical_sha256']))
    assert len(out)==len({x['case'] for x in out})==32
    assert out[-1]['case']==ids['ImperialCollegeLondon__proCAT-503']==EXCLUDED==prev.EXCLUDED
    assert [x['case'] for x in out[-12:-1]]==list(prev.GATE_CASES[:-1])
    return out,split,ids


def historical(item):
    folder,pin=item
    path=folder/'delivery_archive.json'
    r=read(path)
    assert pin==r['sha256']
    proof=dict(r,key=PREFIX+r['object_suffix'],layout='delivery',kind=NAME)
    _,raw=full_read(proof,True)
    assert members(raw,proof)==r['members']
    report=dict(sha256=pin,receipt_sha256=digest(path.read_bytes()),members=r['members'])
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for key,kind,part in [('worker/worker-evidence.tar.gz','output','worker'),('platform/bootstrap.tar.gz','delivery','platform')]:
            if r.get(part+'_sha256'):
                data=t.extractfile(key).read()
                assert digest(data)==r[part+'_sha256']
                count=r[part+'_members']
                assert members(data,dict(proof,layout=kind,members=count))==count
                report[part+'_members']=count
        if folder==V14:
            assert digest(path.read_bytes())==V14_RECEIPT
            assert report['members']==355 and report['worker_members']==196
            assert json.load(t.extractfile('light_results/authorization.json'))==prev.AUTH
            for f,h in prev.FROZEN.items():
                assert digest(t.extractfile('submitted/'+f).read())==h
        if 'audit/baseline.private.json' in t.getnames():
            return report,json.load(t.extractfile('audit/baseline.private.json'))['oss']
        return report,None


def check(final=False):
    count=scope()
    plan()
    verify(AUTH)
    prev.verify(P0/'p0_acceptance.json',V14/'authorization.json')
    prev.sealed_gate(PUBLIC.parent/prev.V6_NAME/'rock_two_wave_gate.json')
    for f,h in prev.FROZEN.items():
        assert digest((SNAP/f).read_bytes())==h
        if f.startswith('phase2b_rev8_resume/'):
            assert digest((LOCAL.parent/f).read_bytes())==h
    chain=[(P0/n,read(P0/n/'delivery_archive.json')['sha256']) for n in ('p0_initial','p0_repair','p0_revalidation')]
    chain.extend([(P0,prev.DELIVERY),(PUBLIC.parent/'phase2c_probes_paid',prev.PAID_DELIVERY)])
    chain.extend((PUBLIC.parent/getattr(prev,f'V{i}_NAME'),getattr(prev,f'V{i}_DELIVERY')) for i in range(1,14))
    chain.append((V14,V14_DELIVERY))
    current=listing()
    own='oss://'+BUCKET+'/'+SCOPE
    assert final or not any(k.startswith(own) for k in current)
    current={k:v for k,v in current.items() if not k.startswith(own)}
    base=dict(current)
    reports={}
    with ThreadPoolExecutor(4) as pool:
        for (folder,_),(report,inventory) in zip(reversed(chain),pool.map(historical,reversed(chain))):
            reports[folder.name]=report
            if folder==P0 or folder.parent==P0:
                continue
            prefix=own.replace(NAME,folder.name)
            base={k:v for k,v in base.items() if not k.startswith(prefix)}
            assert inventory==base,folder.name
    out=dict(status='passed',baseline=BASELINE,git_files=count,oss_objects=len(current),
             metadata_sha256=canonical(current),deliveries=reports,frozen=prev.FROZEN,
             p0_sha256=prev.P0_SHA,v6_gate_sha256=prev.V6_GATE,source_sha256=SOURCE,split_sha256=SPLIT,**ZERO)
    if final:
        assert read(PUBLIC/'historical_integrity.json')==out
        out['verified_after_execution']=True
    write(PUBLIC/'historical_integrity.json',out)
    write(PUBLIC/'authorization.json',AUTH)
    print('verified',count,len(current),len(reports))


if __name__=='__main__':
    import sys
    check('--final' in sys.argv)
