"""Exact Git, split and OSS lineage, including both layers of the v14 delivery."""
from concurrent.futures import ThreadPoolExecutor
import io
import re
import subprocess
import tarfile
from .contract import *
from ..phase2c_1.history import historical,plan as original_plan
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
    assert git('rev-parse','HEAD').decode().strip()==FORENSIC_COMMIT
    assert git('rev-parse','HEAD^').decode().strip()==BASELINE
    assert set(git('diff','--name-only',BASELINE,FORENSIC_COMMIT).decode().splitlines())=={
        str((PUBLIC/k).relative_to(ROOT)) for k in ('r2_s015_forensics.json','PHASE2C_1B_SEED42_R2_3_V2_REPORT.md')}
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


def selected():
    frozen,split,ids=original_plan()
    subset=[c for c in frozen if c['seed']==42 or c['role']=='shared_validation']
    assert [c['case'] for c in subset]==TRAIN+VAL
    prior=read(PUBLIC.parent/PRE/'source32_rock_audit.json')['rows']
    assert all(next(r for r in prior if r['case']==k)['verified_live']==(k not in GATE) for k in TRAIN+VAL)
    return subset,dict(seeds={'42':split['seeds']['42']},validation=split['validation'],
                       lineage_sha256=digest(json.dumps(split,sort_keys=True).encode()))

def check(final=False):
    count=scope()
    selected()
    a=PUBLIC.parent/PRE
    p=a/'delivery_archive.json'
    assert digest(p.read_bytes())==RECEIPT_A
    proof=read(p)
    assert proof['sha256']==DELIVERY_A
    from ..phase2c_1.delivery import verify_nested
    row=dict(proof,key=PREFIX+proof['object_suffix'],kind=PRE,layout='delivery')
    _,raw=full_read(row,True)
    assert members(raw,row)==proof['members']
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for w in proof['workers']:
            data=t.extractfile(w['run']+'/worker.tar.gz').read()
            verify_nested(data,dict(w,bytes=len(data),layout='output',kind=PRE))
        for doc in ('source32_rock_audit','historical_integrity','authorization'):
            assert t.extractfile('results/'+doc+'.json').read()==(a/(doc+'.json')).read_bytes()
    prior=read(a/'historical_integrity.json')
    old=PUBLIC.parent/PRIOR
    assert digest((old/'delivery_archive.json').read_bytes())==PRIOR_RECEIPT
    receipt=read(old/'delivery_archive.json')
    assert receipt['sha256']==PRIOR_DELIVERY
    from ..phase2c_1b_seed42.delivery import verify_all
    verify_all(receipt)
    q=receipt['quarantine_archive']
    assert (q['object_suffix'],q['sha256'],q['bytes'],q['members'])==(QUARANTINED_BASELINE_SUFFIX,QUARANTINED_BASELINE_SHA256,171778,64)
    _,data=full_read(dict(q,key=PREFIX+q['object_suffix']),True)
    from .adoption import adopt
    import tempfile
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        _,_,verification=adopt(data,Path(d))
    assert read(old/'gate0_shared_val3_audit.json')['passed']
    if not final:
        (WORK/'baseline.tar.gz').write_bytes(data)
        write(PUBLIC/'baseline_adoption.json',verification)
    else:
        assert read(PUBLIC/'baseline_adoption.json')==verification
    r1=PUBLIC.parent/R1
    assert digest((r1/'delivery_archive.json').read_bytes())==PRIOR_R1_RECEIPT
    last=read(r1/'delivery_archive.json')
    assert last['sha256']==PRIOR_R1_DELIVERY
    from ..phase2c_1b_seed42_r1.delivery import verify_all as verify_r1
    verify_r1(last)
    assert read(r1/'seed42_r1_summary.json')['cumulative_confirmed_tokens']==22349281
    v2=PUBLIC.parent/V2
    assert digest((v2/'delivery_archive.json').read_bytes())==PRIOR_R1_V2_RECEIPT
    v2proof=read(v2/'delivery_archive.json')
    assert v2proof['sha256']==PRIOR_R1_V2_DELIVERY
    from ..phase2c_1b_seed42_r1_v2.delivery import verify_all as verify_v2
    verify_v2(v2proof)
    assert read(v2/'seed42_r1_summary.json')['cumulative_confirmed_tokens']==22349281
    v3=PUBLIC.parent/V3
    assert digest((v3/'delivery_archive.json').read_bytes())==PRIOR_R1_V3_RECEIPT
    v3proof=read(v3/'delivery_archive.json')
    assert v3proof['sha256']==PRIOR_R1_V3_DELIVERY
    from ..phase2c_1b_seed42_r1_v3.delivery import verify_all as verify_v3
    verify_v3(v3proof)
    assert read(v3/'seed42_r1_summary.json')['cumulative_confirmed_tokens']==25578134
    inventory_v3=read(v3/'historical_integrity.json')
    v4=PUBLIC.parent/V4
    assert digest((v4/'delivery_archive.json').read_bytes())==PRIOR_R1_V4_RECEIPT
    v4proof=read(v4/'delivery_archive.json')
    assert v4proof['sha256']==PRIOR_R1_V4_DELIVERY
    from ..phase2c_1b_seed42_r1_v4.delivery import verify_all as verify_v4
    verify_v4(v4proof)
    assert read(v4/'seed42_r1_summary.json')['cumulative_confirmed_tokens']==35032304
    inventory_v4=read(v4/'historical_integrity.json')
    v5=PUBLIC.parent/V5
    assert digest((v5/'delivery_archive.json').read_bytes())==PRIOR_R1_V5_RECEIPT
    v5proof=read(v5/'delivery_archive.json')
    assert v5proof['sha256']==PRIOR_R1_V5_DELIVERY
    from ..phase2c_1b_seed42_r1_v5.delivery import verify_all as verify_v5
    verify_v5(v5proof)
    assert read(v5/'seed42_r1_summary.json')['cumulative_confirmed_tokens']==54997304
    old_run=PUBLIC.parent/PREVIOUS_RUN
    assert digest((old_run/'delivery_archive.json').read_bytes())==PRIOR_R2_3_RECEIPT
    old_proof=read(old_run/'delivery_archive.json')
    assert old_proof['sha256']==PRIOR_R2_3_DELIVERY
    from ..phase2c_1b_seed42_r2_3.delivery import verify_all as verify_old_run
    verify_old_run(old_proof)
    assert read(old_run/'seed42_r2_3_summary.json')['cumulative_confirmed_tokens']==HISTORICAL_CONFIRMED
    old_inventory=read(old_run/'historical_integrity.json')
    inventory_v5=read(v5/'historical_integrity.json')
    checkpoint,=v5proof['nested_checkpoints']
    assert checkpoint['sha256']==ROUND1_CHECKPOINT_SHA256 and checkpoint['label']=='round-1'
    _,raw=full_read(dict(checkpoint,key=PREFIX+ROUND1_CHECKPOINT_SUFFIX),True)
    assert digest(raw)==ROUND1_CHECKPOINT_SHA256
    from .checkpoints import restore
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        root=Path(d)
        r=restore([('baseline',data,QUARANTINED_BASELINE_SHA256),('round-1',raw,ROUND1_CHECKPOINT_SHA256)],root,root/'copy.sqlite')
        assert (r['h_sha256'],r['g_sha256'],r['validation_score'])==(H0,G1,.2)
    if not final:(WORK/'round1.tar.gz').write_bytes(raw)
    else:assert (WORK/'round1.tar.gz').read_bytes()==raw
    inventory_v2=read(v2/'historical_integrity.json')
    inventory_r1=read(r1/'historical_integrity.json')
    prior_inventory=read(old/'historical_integrity.json')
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
    chain.append((V14,prior["deliveries"][prev.NAME]["sha256"]))
    current=listing()
    own='oss://'+BUCKET+'/'+SCOPE
    assert final or not any(k.startswith(own) for k in current)
    current={k:v for k,v in current.items() if not k.startswith(own)}
    pre_old={k:v for k,v in current.items() if not k.startswith(own.replace(NAME,PREVIOUS_RUN))}
    assert canonical(pre_old)==old_inventory['metadata_sha256']
    pre_v5={k:v for k,v in pre_old.items() if not k.startswith(own.replace(NAME,V5))}
    assert canonical(pre_v5)==inventory_v5['metadata_sha256']
    pre_v4={k:v for k,v in pre_v5.items() if not k.startswith(own.replace(NAME,V4))}
    assert canonical(pre_v4)==inventory_v4['metadata_sha256']
    pre_v3={k:v for k,v in pre_v4.items() if not k.startswith(own.replace(NAME,V3))}
    assert canonical(pre_v3)==inventory_v3['metadata_sha256']
    pre_v2={k:v for k,v in pre_v3.items() if not k.startswith(own.replace(NAME,V2))}
    assert canonical(pre_v2)==inventory_v2['metadata_sha256']
    pre_r1={k:v for k,v in pre_v2.items() if not k.startswith(own.replace(NAME,R1))}
    assert canonical(pre_r1)==inventory_r1['metadata_sha256']
    previous={k:v for k,v in pre_r1.items() if not k.startswith(own.replace(NAME,PRIOR))}
    assert canonical(previous)==prior_inventory['metadata_sha256']
    base={k:v for k,v in previous.items() if not k.startswith(own.replace(NAME,PRE))}
    assert canonical(base)==prior['metadata_sha256']
    reports={}
    with ThreadPoolExecutor(4) as pool:
        for (folder,_),(report,inventory) in zip(reversed(chain),pool.map(historical,reversed(chain))):
            reports[folder.name]=report
            if folder==P0 or folder.parent==P0:
                continue
            prefix=own.replace(NAME,folder.name)
            base={k:v for k,v in base.items() if not k.startswith(prefix)}
            assert inventory==base,folder.name
    assert reports==prior['deliveries']
    reports[PRE]=proof
    assert reports==prior_inventory['deliveries']
    reports[PRIOR]=receipt
    assert reports==inventory_r1['deliveries']
    reports[R1]=last
    assert reports==inventory_v2['deliveries']
    reports[V2]=v2proof
    assert reports==inventory_v3['deliveries']
    reports[V3]=v3proof
    assert reports==inventory_v4['deliveries']
    reports[V4]=v4proof
    assert reports==inventory_v5['deliveries']
    reports[V5]=v5proof
    assert reports==old_inventory['deliveries']
    reports[PREVIOUS_RUN]=old_proof
    out=dict(status='passed',baseline=BASELINE,git_files=count,oss_objects=len(current),
             metadata_sha256=canonical(current),deliveries=reports,frozen=prev.FROZEN,
             p0_sha256=prev.P0_SHA,v6_gate_sha256=prev.V6_GATE,source_sha256=SOURCE,split_sha256=SPLIT,model_calls_in_check=0)
    if final:
        assert read(PUBLIC/'historical_integrity.json')==out
        out['verified_after_execution']=True
    write(PUBLIC/'historical_integrity.json',out)
    write(PUBLIC/'authorization.json',AUTH)
    print('verified',count,len(current),len(reports))


if __name__=='__main__':
    import sys
    check('--final' in sys.argv)
