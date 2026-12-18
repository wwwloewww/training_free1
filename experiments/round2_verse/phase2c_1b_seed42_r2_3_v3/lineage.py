"""Separate v3 transport; unchanged v2 budget identity and scientific policy."""
from ..phase2c_1b_seed42_r2_3_v2 import control as v2,delivery
from ..phase2c_1b_seed42_r2_3_v2.history import *
from .recover import DELIVERY,WORKER,recover
from .cloud_ack import require
import gzip
HEAD='3bb94ee87a62b9526af3a409c917073bd847bb12'
LOCAL=Path(__file__).resolve().parent
WORK=v2.WORK.with_name(LOCAL.name)
PUBLIC=v2.PUBLIC.with_name(LOCAL.name)
SCOPE=PREFIX+'round2_verse/'+LOCAL.name+'/resume/'
RUN=WORK/'resume'
BUNDLE=RUN/'bundle'
JOB='tf1-seed42-r2-outer-r3-v3'
PREFIX_RUN=SCOPE+'seed42/'
def scope():
    def git(*args):return subprocess.check_output(['git',*args],cwd=ROOT)
    require(git('rev-parse','HEAD').decode().strip()==HEAD)
    paths=set(git('ls-files','--others','--exclude-standard','-z').decode().split('\0'))
    for f,h in MEMOS.items():
        require(f in paths and digest((ROOT/f).read_bytes())==h)
        paths.remove(f)
    for args in ([],['--cached']):
        paths.update(git('diff',*args,'--name-only','--no-renames','-z',HEAD).decode().split('\0'))
    require(all(f.startswith(tuple(str(p.relative_to(ROOT))+'/' for p in [PUBLIC,LOCAL])) for f in paths-{'','LOG.md'}))
    require((ROOT/'LOG.md').read_bytes().startswith(git('show',HEAD+':LOG.md')))
    verify(AUTH)
    v2.forensic_gate()
    selected()
    for f,h in prev.FROZEN.items():
        require(digest((SNAP/f).read_bytes())==h)
        if f.startswith('phase2b_rev8_resume/'):require(digest((LOCAL.parent/f).read_bytes())==h)

def history(final=False):
    scope()
    prior=read(v2.PUBLIC/'historical_integrity.json')
    current=listing()
    own='oss://'+BUCKET+'/'+SCOPE.split('resume/')[0]
    stable={k:v for k,v in current.items() if not k.startswith(own)}
    original={k:v for k,v in stable.items() if not k.startswith('oss://'+BUCKET+'/'+v2.SCOPE)}
    require(prior['verified_after_execution'] and canonical(original)==prior['metadata_sha256'])
    proof=read(v2.PUBLIC/'delivery_archive.json')
    require(proof['sha256']==DELIVERY and proof['worker_sha256']==WORKER)
    row=dict(proof,key=delivery.KEY,layout='delivery',kind=NAME)
    _,data=full_read(row,True)
    require(digest(data)==DELIVERY and members(data,row)==proof['members'])
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)),mode='r:') as t:
        raw=t.extractfile('worker/results.tar.gz').read()
        receipts=json.load(t.extractfile('public/grade_receipts.json'))
        outer,report=recover(raw,receipts)
        require(report==read(PUBLIC/'r2_recovery.json'))
        require(receipts==read(v2.PUBLIC/'grade_receipts.json'))
    if not final:(WORK/'worker.gz').write_bytes(raw)
    for tag,suffix,h,n in [('baseline',QUARANTINED_BASELINE_SUFFIX,QUARANTINED_BASELINE_SHA256,171778),
            ('round1',ROUND1_CHECKPOINT_SUFFIX,ROUND1_CHECKPOINT_SHA256,275112)]:
        _,b=full_read(dict(key=PREFIX+suffix,sha256=h,bytes=n),True)
        require(digest(b)==h)
        p=WORK/(tag+'.tar.gz')
        if final:require(p.read_bytes()==b)
        else:p.write_bytes(b)
    result=dict(status='passed',baseline=HEAD,oss_objects=len(stable),metadata_sha256=canonical(stable),
      previous_sha256=DELIVERY,worker_sha256=WORKER,previous_inventory_sha256=canonical(original),
      split_sha256=SPLIT,frozen=prev.FROZEN,model_calls_in_check=0)
    if final:
        require(read(PUBLIC/'historical_integrity.json')==result)
        result['verified_after_execution']=True
    write(PUBLIC/'historical_integrity.json',result)
    print('lineage verified')
if __name__=='__main__':history()
