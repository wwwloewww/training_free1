"""Submit a CPU-only independent test. Collect only after terminal status."""
from ..phase2c_1b_seed42_r2_3_v2 import control as old
from .cloud_ack import TOOL_SHA,require,sha
from pathlib import Path
import uuid,subprocess,sys,re,json,shutil,time

here=Path(__file__).resolve().parent
work=old.WORK.with_name(here.name)
public=old.PUBLIC.with_name(here.name)
intent=work/'smoke.json'

def launch():
    require(not intent.exists())
    checks=[]
    for args in [('queue','list'),('queue','show_quota'),('queue','jobs','--queue','nebula_dev','--status','RUNNING,QUEUING')]:
        out=old.cli(*args,'--project','nebula_trial')
        if args[1]=='list':
            require('nebula_dev' in out)
        checks.append(sha(out.encode()))
    token=uuid.uuid4().hex[:12]
    job='tf1-cloud-ack-'+token
    prefix=old.SCOPE.rstrip('/').rsplit('/',1)[0]+'/'+here.name+'/synthetic/'+token+'/'
    s=old.store()
    def put(k):
        return s.sign_url('PUT',prefix+k,7200,headers={'Content-Type':'application/octet-stream','x-oss-forbid-overwrite':'true'})
    def get(k):
        return s.sign_url('GET',prefix+k,7200)
    slots={k:dict(get=get(k),put=put(k),ack=get(k+'.ack'),ack_put=put(k+'.ack'))
           for k in ['0','1','2','3','4','bad','round-2','round-3']}
    binary=old.SCOPE.split('phase2c_1b_seed42')[0]+'phase2b/storage-tools/'+TOOL_SHA+'/ossutil64'
    require(s.get_object_meta(binary).content_length==11304833)
    cfg=dict(slots=slots,result=put('result.json'),tool=s.sign_url('GET',binary,7200))
    bundle=work/token
    bundle.mkdir(parents=True,mode=0o700)
    for name in ['cloud_ack','worker','contract','checkpoints','durable']:
        shutil.copyfile((here if name in ('cloud_ack','worker') else old.LOCAL)/(name+'.py'),bundle/(name+'.py'))
    old.write(bundle/'cluster.json',dict(worker=dict(cpu=400,gpu=0,memory=8192)))
    old.write(bundle/'private.json',cfg)
    meta=dict(prefix=prefix,job=job,checks=checks,code={p.name:sha(p.read_bytes()) for p in bundle.glob('*.py')})
    old.write(intent,meta)
    args=['run','mdl','--nebula_project','nebula_trial','--queue','nebula_dev','--nebula_work_dir',str(bundle),
          '--worker_count','1','--worker_cpu','4','--worker_gpu','0','--worker_memory','8192',
          '--algo_name','pytorch260','--sys_env',old.PIP_ENV,'--entry','worker.py','--job_name',job,'--max_failover_times','0']
    try:
        result=subprocess.run(['nebula-cli',*args],env=old.clean_env(),capture_output=True,text=True,timeout=240)
        ids=set(re.findall(r'\b[0-9a-f]{32}\b',result.stdout+'\n'+result.stderr))
        if len(ids)!=1:
            print('Reconcile job name before further submissions',job,result.returncode)
        require(len(ids)==1)
        meta['task_id']=ids.pop()
        old.write(intent,meta)
        print(meta['task_id'])
    finally:
        (bundle/'private.json').unlink()

def collect():
    meta=old.read(intent)
    out=old.cli('task','get',meta['task_id'])
    status=re.search(r'^\s*Status\s+(\S+)',re.sub(r'\x1b\[[0-9;]*m','',out),re.M)[1].upper()
    print(status)
    if status not in old.TERMINAL:
        return
    s=old.store()
    prefix=meta['prefix']
    result=json.loads(s.get_object(prefix+'result.json').read())
    print(result)
    require(status=='SUCCESS' and result['passed'] and not s.object_exists(prefix+'bad.ack'))
    require(result['grades']==5 and result['idempotent'] and result['mismatch_rejected'])
    require(result['cli_sha256']==TOOL_SHA and result['api_tokens']==result['model_api_calls']==result['mac_ack_count']==0)
    for k in ['0','1','2','3','4','round-2','round-3']:
        proof=json.loads(s.get_object(prefix+k+'.ack').read())
        data=s.get_object(prefix+k).read()
        require(sha(data)==proof['sha256'] and len(data)==proof['bytes'])
        if k.startswith('round'):
            require(result[k]==proof and old.inspect(data)==proof['members'])
    old.write(public/'cloud_ack_smoke.json',dict(meta,status=status,result=result,verified_acks=7))

if __name__=='__main__':
    {'launch':launch,'collect':collect}[sys.argv[1]]()
