"""Local controller: exactly one submission, Bailian-only handoff, no Mac ACK."""
from build import *
import time,re,uuid,urllib.parse
from experiments.round2_verse.phase2c_1b_seed42_r2_3_v2.control import cli,store,PIP_ENV,TERMINAL,sign_transfer,check_engine_config,clean_env,ROUTE,transport
from experiments.round2_verse.phase2c_1b_seed42_r2_3_v3.cloud_ack import TOOL_SHA
from experiments.round2_verse.phase2b_rev8_resume.credential_envelope import envelope
BASE_KEY='visual-intelligence/shucaizhou/training-free1/round2_verse/'
SCOPE=BASE_KEY+NAME+'/'
PRIOR_SCOPE=SCOPE
SCOPE+='resume/'
ENV=SCOPE+'bailian-envelope.json'
JOB='trainingfree1-cell2-imo-swap-seed42-resume'
LABELS=['S0']+[a+'-R'+str(i) for a in ARM for i in (1,2,3)]
def point(k):return (PRIOR_SCOPE if k=='S0' else SCOPE)+'checkpoints/'+k+'/evidence.tar.gz'
def manifest():
    return {str(p.relative_to(B)):sha(p.read_bytes()) for p in sorted(B.rglob('*')) if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}
def tests(tag):
    env=dict(clean_env(),SWAP_TEST_SITE=os.environ.get('SWAP_TEST_SITE',''),PYTHONPATH=os.pathsep.join(map(str,[B,B/'patched',D])),PYTHONDONTWRITEBYTECODE='1',PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    args=[sys.executable,'-B',str(D/'pytest_local.py'),str(D/'test_swap.py')]
    run=subprocess.run(args,env=env,capture_output=True,timeout=180)
    data=run.stdout+run.stderr
    (T/(tag+'.log')).write_bytes(data)
    assert run.returncode==0,tag
    n=int(re.search(rb'(\d+) passed',data)[1]);assert n>=12
    path=P/'unit_evidence.json';proof=read(path) if path.exists() else {}
    proof[tag]=dict(tests=n,sha256=sha(data),model_api_calls=0,api_tokens=0,privacy_hits=0)
    write(path,proof)
    print(tag,n,flush=True)
def stage0():
    build()
    write(P/'historical_integrity.json',dict(baseline=BASE,prior_delivery=PRIOR,checkpoint=ARCHIVE,frozen=read(D/'pins.json'),csv_pins=CSV,seed=S0,trees=read(B/'trees.json'),net_injection=[0,2231,329],before=True))
    tests('offline')
    tests('packaging')
    write(T/'tested.json',manifest())
def ready():
    baseline();check(B)
    assert read(P/'authorization.json')==AUTH and read(T/'tested.json')==manifest()
    assert all(read(P/'unit_evidence.json')[k]['tests']>=12 for k in ('offline','packaging'))
    assert not (T/'intent.json').exists()
    r=read(P.parent.parent/'phase2c_1b_seed42_r2_3_v3/cloud_ack_smoke.json')
    assert r['verified_acks']==7 and r['status']=='SUCCESS' and r['code']['cloud_ack.py']==sha((B/'cloud_ack.py').read_bytes())
    return True
def prepare():
    assert AUTH['paid_resume_enabled'] and 0<NEW_ARM_LIMIT<=REMAINING//3
    journal=read(P/"unit_evidence.json")["journal"]
    assert journal["verified"] and journal["code"]==sha((B/"recovery.py").read_bytes())
    check_transport=read(P/'unit_evidence.json')['transport']
    assert check_transport['worker']==sha((B/'worker.py').read_bytes()) and check_transport['cli_readback']
    ready()
    import oss2
    s=store()
    assert not list(oss2.ObjectIterator(s,prefix=SCOPE))
    route=read(ROUTE)
    assert route['provider']=='bailian' and route['credential']['type']=='macos_keychain'
    parsed=urllib.parse.urlsplit(route['base_url'])
    assert parsed.scheme=='https' and parsed.hostname.endswith('.aliyuncs.com') and not (parsed.username or parsed.query or parsed.fragment)
    def get(k):return s.sign_url('GET',k,86400)
    def put(k,mime='application/octet-stream',immutable=True):
        assert k.startswith(SCOPE)
        headers={'Content-Type':mime}
        if immutable:headers['x-oss-forbid-overwrite']='true'
        return s.sign_url('PUT',k,86400,headers=headers)
    def spec(k):return dict(get=get(k),put=put(k),ack=get(k+'.ack'),ack_put=put(k+'.ack'))
    inputs=read(B/'imo_input_restore_plan.json')['source_archive']['object_key']
    tool=BASE_KEY+'phase2b/storage-tools/'+TOOL_SHA+'/ossutil64'
    assert s.object_exists(inputs) and s.object_exists(tool)
    cfg=dict(operation=NAME,base=route['base_url'],run_id=uuid.uuid4().hex[:12],nonce=uuid.uuid4().hex,
        envelope=get(ENV),input=get(inputs),tool=get(tool),points={k:spec(point(k)) for k in LABELS[1:]},
        s0=get(point('S0')),s0_ack=get(point('S0')+'.ack'),
        journal=dict(put=put(SCOPE+'ledger.gz',immutable=False),get=get(SCOPE+'ledger.gz')),
        hard_token_budget=TOTAL,model_calls_allowed=True,status_put=put(SCOPE+'status.json','application/json',False),results_put=put(SCOPE+'results.tar.gz'))
    write(B/'private-offline.json',cfg)
    write(B/'private-transfer.json',sign_transfer(s,SCOPE))
    write(B/'source-manifest.json',dict(files={**manifest(),**{p.name:sha(p.read_bytes()) for p in B.glob('private-*.json')}},baseline=BASE))
    check_engine_config(B)
def transfer(obs):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    cfg=read(B/'private-offline.json')
    assert obs['nonce']==cfg['nonce'] and cfg['run_id']==obs['run_id'] and not obs['model_key_read']
    assert time.time()-obs['heartbeat_unix']<110
    pem=obs['pem'].encode();pub=serialization.load_pem_public_key(pem)
    assert isinstance(pub,rsa.RSAPublicKey) and pub.key_size==3072
    s=store();assert not s.object_exists(ENV)
    loc=read(ROUTE)['credential']
    value=subprocess.check_output(['/usr/bin/security','find-generic-password','-s',loc['service'],'-a',loc['account'],'-w'],env=clean_env(),timeout=30).decode().strip()
    assert value
    payload=json.dumps(transport().envelope(value,pem,cfg['run_id'],cfg['nonce'])).encode()
    del value
    (T/'sent').touch(exist_ok=False)
    s.put_object(ENV,payload,headers={'x-oss-forbid-overwrite':'true'})
    assert s.get_object(ENV).read()==payload
def cleanup():
    s=store()
    if s.object_exists(ENV):s.delete_object(ENV)
    assert not s.object_exists(ENV)
    write(T/'cleanup.json',dict(remaining=0))
def status():
    tid=read(T/'task.json')['task_id']
    out=cli('task','get',tid)
    platform=re.search(r'^\s*Status\s+(\S+)',re.sub(r'\x1b\[[0-9;]*m','',out),re.M)[1].upper()
    s=store();k=SCOPE+'status.json'
    obs=json.loads(s.get_object(k).read()) if s.object_exists(k) else {}
    if obs:assert obs['phase']==NAME
    write(T/'latest.json',obs)
    print(platform,{k:obs[k] for k in ('step','status','committed','api_tokens','model_api_calls','error_type','terminal','handoff_complete') if k in obs},flush=True)
    return platform,obs
def watch():
    while True:
        platform,obs=status()
        if platform in TERMINAL:cleanup();return
        if obs.get('step')=='awaiting_credentials' and not (T/'sent').exists():transfer(obs)
        if obs.get('received') and not (T/'cleanup.json').exists():cleanup()
        if obs.get('handoff_complete'):return
        time.sleep(12)
def launch():
    prepare()
    ready()
    checks=[]
    for args in (['queue','list'],['queue','show_quota'],['queue','jobs','--queue','nebula_dev','--status','RUNNING,QUEUING']):
        out=cli(*args,'--project','nebula_trial')
        if args[1]=='list':assert 'nebula_dev' in out
        checks.append(dict(query=args,sha256=sha(out.encode()),time=time.time()))
    existing=cli('task','list','--job_name',JOB,'--output','json','--silent','--nebula_project','nebula_trial')
    assert not existing.strip() or 'No tasks found' in existing or json.loads(existing)==[]
    args=['run','mdl','--nebula_project','nebula_trial','--queue','nebula_dev','--nebula_work_dir',str(B),
          '--worker_count','1','--worker_cpu','12','--worker_gpu','0','--worker_memory','24576',
          '--algo_name','pytorch260','--sys_env',PIP_ENV,'--entry','worker.py','--job_name',JOB,'--max_failover_times','0']
    with (T/'intent.json').open('x') as f:json.dump(dict(resource_checks=checks,manifest=sha((B/'source-manifest.json').read_bytes()),job=JOB),f)
    result=subprocess.run(['nebula-cli',*args],env=clean_env(),capture_output=True,text=True,timeout=240)
    ids=set(re.findall(r'\b[0-9a-f]{32}\b',result.stdout+'\n'+result.stderr))
    assert len(ids)==1,'Reconcile existing intent before continuing'
    info=dict(task_id=ids.pop(),exit_code=result.returncode)
    write(T/'task.json',info)
    print(info,flush=True)
    watch()
if __name__=='__main__':
    {'stage0':stage0,'ready':ready,'launch':launch,'status':status,'watch':watch}[sys.argv[1]]()
