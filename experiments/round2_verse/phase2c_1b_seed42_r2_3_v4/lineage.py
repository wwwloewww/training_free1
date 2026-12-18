"""Separate v4 transport; unchanged v2 budget identity and scientific policy."""
from ..phase2c_1b_seed42_r2_3_v2 import control as v2,delivery
from ..phase2c_1b_seed42_r2_3_v2.history import *
from ..phase2c_1b_seed42_r2_3_v3 import delivery as prior_run
DELIVERY='ad5b2e73f9d75ee49bece4549cb54bce342999f23e71a714559aa7946c01ec32'
WORKER='ef46556b1f226722fd16a9ff1509502708d46ae520305896a3a1f1c5d13be2eb'
R2='ae8018ea65a7acac8477b305e4157e9b1253e1c1ef8b3155f5ef1e5686373b2c'
from ..phase2c_1b_seed42_r2_3_v3.cloud_ack import require
import gzip
HEAD='f1d3920111575617208b38cb16172715b7a19cd8'
LOCAL=Path(__file__).resolve().parent
WORK=v2.WORK.with_name(LOCAL.name)
PUBLIC=prior_run.PUBLIC.with_name(LOCAL.name)
SCOPE=PREFIX+'round2_verse/'+LOCAL.name+'/resume/'
RUN=WORK/'resume'
BUNDLE=RUN/'bundle'
JOB='tf1-seed42-r3-replay-v4'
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
    prior=read(prior_run.PUBLIC/'historical_integrity.json')
    current=listing()
    own='oss://'+BUCKET+'/'+SCOPE.split('resume/')[0]
    stable={k:v for k,v in current.items() if not k.startswith(own)}
    original={k:v for k,v in stable.items() if not k.startswith('oss://'+BUCKET+'/'+prior_run.SCOPE.split('resume/')[0])}
    require(prior['verified_after_execution'] and canonical(original)==prior['metadata_sha256'])
    proof=read(prior_run.PUBLIC/'delivery_archive.json')
    require(proof['sha256']==DELIVERY and proof['worker_sha256']==WORKER)
    row=dict(proof,key=prior_run.KEY,layout='delivery',kind=NAME)
    _,data=full_read(row,True)
    require(digest(data)==DELIVERY and members(data,row)==proof['members'])
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)),mode='r:') as t:
        raw=t.extractfile('worker/results.tar.gz').read()
        receipts=json.load(t.extractfile('public/grade_receipts.json'))
        require(digest(raw)==WORKER)
        r2=t.extractfile('round-2/evidence.tar.gz').read()
        require(digest(r2)==R2 and v2.inspect(r2)==28)
        if not final:(WORK/'round2.tar.gz').write_bytes(r2)
        else:require((WORK/'round2.tar.gz').read_bytes()==r2)
        require(len(receipts)==8 and all(r['cli_verified'] and r['worker_confirmed'] for r in receipts))
        require(delivery.ledger(delivery.Evidence(tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw)))))[0]['api_tokens']==29847190)
        require(receipts==read(prior_run.PUBLIC/'grade_receipts.json'))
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
