"""ROCK-only handoff. Never import paid launchers or inherit the full local environment."""
import os
import time
import uuid
import shutil
import subprocess
import re
import sys
from .history import *
from .envelopes import transport
from .policy import *
from infra.oss import bucket

RUN=WORK/'source32-ramp-r2'
BUNDLE=RUN/'bundle'
PREFIX_RUN=SCOPE+RUN.name+'/'
ENV_KEY=PREFIX_RUN+'rock-envelope.json'
JOB='trainingfree1-2c1a-source32-ramp-r2'
TERMINAL={'SUCCESS','FAILED','STOPPED','KILLED','CANCELLED','CANCELED'}


def store():
    b=bucket()
    b.session.session.trust_env=False
    return b


def cli(*args,timeout=120):
    result=subprocess.run(['nebula-cli',*args],text=True,capture_output=True,env=clean_env(),timeout=timeout)
    if result.returncode:
        raise RuntimeError('Nebula CLI failed: '+args[0]+' '+args[1])
    return result.stdout


def continuation():
    global RUN,BUNDLE,PREFIX_RUN,ENV_KEY,JOB
    assert RUN.name=='source32-ramp-r2'
    receipt=read(PUBLIC/'ramp_interruption.json')
    assert receipt['remaining_active_instances']==0 and receipt['checkpoints']==160
    assert receipt['terminal_sha256']==digest((PUBLIC/'terminal_checks.json').read_bytes())
    assert read(PUBLIC/'resume_gate.json')['receipt_sha256']==digest((PUBLIC/'ramp_interruption.json').read_bytes())
    RUN=WORK/'ramp-down'
    BUNDLE=RUN/'bundle'
    PREFIX_RUN=SCOPE+RUN.name+'/'
    ENV_KEY=PREFIX_RUN+'rock-envelope.json'
    JOB='trainingfree1-2c1a-ramp-down'


def bundle(path):
    path.mkdir(mode=0o700,parents=True)
    previous=os.umask(0o022)
    try:
        for name in ('policy','rock_api','rock_session','gates','durable','worker','envelopes',
                     'engine','audit','isolation','rounds','test_preflight'):
            shutil.copyfile(LOCAL/(name+'.py'),path/(name+'.py'))
        package=path/'phase2b_rev8_resume'
        package.mkdir()
        (package/'__init__.py').touch()
        for name in ('restore_imo_inputs.py','credential_envelope.py','task_cache.py'):
            shutil.copyfile(LOCAL.parent/'phase2b_rev8_resume'/name,package/name)
        shutil.copyfile(LOCAL.parent/'evidence.py',path/'evidence.py')
        for name in ('cluster.json','containers-stage1a.conf'):
            assert digest((SNAP/name).read_bytes())==read(SNAP.parent/'plan.json')['source_manifest']['files'][name]
            shutil.copyfile(SNAP/name,path/name)
        shutil.copyfile(PUBLIC/'authorization.json',path/'authorization.json')
    finally:
        os.umask(previous)
    assert (path/'containers-stage1a.conf').stat().st_mode & 0o777==0o644
    assert read(path/'cluster.json')['worker']==dict(cpu=1200,gpu=0,memory=24576)


def prepare():
    assert read(PUBLIC/'historical_integrity.json')['status']=='passed'
    verify(read(PUBLIC/'authorization.json'))
    assert not (RUN/'intent.json').exists()
    bundle(BUNDLE)
    uid=next(x.partition('=')[2].strip() for x in (Path.home()/'.nebulactl/config.ini').read_text().splitlines()
             if x.partition('=')[0].strip()=='user_id')
    assert uid.isdigit()
    rows,_,_=plan()
    b=store()
    for key in (ENV_KEY,PREFIX_RUN+'results.tar.gz',PREFIX_RUN+'status.json'):
        assert not b.object_exists(key)
    def get(k):
        assert k.startswith(PREFIX) and '..' not in k.split('/')
        return b.sign_url('GET',k,86400)
    def put(k,mime='application/octet-stream',immutable=False):
        headers={'Content-Type':mime}
        if immutable:
            headers['x-oss-forbid-overwrite']='true'
        return b.sign_url('PUT',k,86400,headers=headers)
    points={}
    for label,count in ([(f'a{i}',min(6,32-i)) for i in range(0,32,6)]+[(f'b{i}',i) for i in LEVELS]):
        for j in range(count):
            name=f'{label}-{j}'
            key=PREFIX_RUN+'points/'+name+'.bin'
            points[name]=dict(get=get(key),put=put(key,immutable=True))
    cfg=dict(plan=rows,run_id='2c1a-'+uuid.uuid4().hex,user_id=uid,checkpoints=points,
             sources={k:get(k) for k in {r['record']['object_key'] for r in rows}},
             status_put=put(PREFIX_RUN+'status.json','application/json'),results_put=put(PREFIX_RUN+'results.tar.gz'),
             envelope_get={'rock':get(ENV_KEY)},nonces={'rock':uuid.uuid4().hex},hard_token_budget=0,model_calls_allowed=False)
    if RUN.name=='ramp-down':
        cfg['resume']=read(PUBLIC/'resume_gate.json')
        cfg['checkpoints']={k:v for k,v in points.items() if k.startswith('b') and not k.startswith('b128-')}
    write(BUNDLE/'private-offline.json',cfg)
    write(BUNDLE/'binding.json',dict(config=digest((BUNDLE/'private-offline.json').read_bytes())))
    write(BUNDLE/'manifest.json',manifest())
    print('prepared',len(points),len(rows))


def manifest():
    return {str(p.relative_to(BUNDLE)):digest(p.read_bytes()) for p in sorted(BUNDLE.rglob('*'))
            if p.is_file() and p.name not in ('manifest.json','private-offline.json')}


def gate():
    verify(read(BUNDLE/'authorization.json'))
    assert manifest()==read(BUNDLE/'manifest.json')
    p=BUNDLE/'private-offline.json'
    assert not p.is_symlink() and p.stat().st_mode&0o777==0o600
    assert digest(p.read_bytes())==read(BUNDLE/'binding.json')['config']
    cfg=read(p)
    assert set(cfg['nonces'])==set(cfg['envelope_get'])=={'rock'}
    assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget']==0 and cfg['plan']==plan()[0]
    assert not any(x.name in ('broker.py','provider.py','bailian.json') for x in BUNDLE.rglob('*'))
    if RUN.name=='source32-ramp-r2' and (RUN/'intent.json').exists():
        assert digest((BUNDLE/'manifest.json').read_bytes())=='2ff242286d8e629b55f5d7543d1a4fc72b4c15fed592f85465894eb26a0b12c5'
        return cfg
    if RUN.name=='ramp-down':
        assert cfg['resume']==read(PUBLIC/'resume_gate.json')
    for p in BUNDLE.glob('*.py'):
        assert digest(p.read_bytes())==digest(((LOCAL.parent if p.name=='evidence.py' else LOCAL)/p.name).read_bytes())
    return cfg


def tests(tag):
    import ast
    root=LOCAL if tag=='offline' else BUNDLE
    env=dict(clean_env(),PYTHONPATH=str(WORK/'tools'),SQLITE326=str(WORK/'tools/libsqlite326.dylib'))
    args=[sys.executable,'-B','-m','pytest','-v','-p','no:cacheprovider','-o','consider_namespace_packages=true',
          str(root) if tag=='offline' else 'test_preflight.py']
    proc=subprocess.run(args,cwd=ROOT if tag=='offline' else root,env=env,umask=0o077,
                        capture_output=True,text=True,timeout=200)
    log=proc.stdout+proc.stderr
    (WORK/(tag+'.log')).write_text(log)
    if proc.returncode:
        print(log[-1800:])
        raise RuntimeError(tag)
    expected=sorted(n.name for p in root.glob('test_*.py') for n in ast.walk(ast.parse(p.read_bytes()))
                    if isinstance(n,ast.FunctionDef) and n.name.startswith('test_'))
    passed=sorted(re.findall(r'::(test_\w+) PASSED',log))
    assert expected==passed and len(passed)>=15
    report=dict(tests=len(passed),log_sha256=digest(log.encode()),**ZERO)
    write(WORK/(tag+'.json'),report)
    print(tag,report,flush=True)


def transfer(cfg,state):
    from cryptography.hazmat.primitives import serialization as pem
    from cryptography.hazmat.primitives.asymmetric import rsa
    assert state['step']=='awaiting_credentials' and state['model_key_read'] is False
    assert time.time()-state['heartbeat_unix']<120 and set(state['public_keys'])=={'rock'}
    row=state['public_keys']['rock']
    pub=row['pem'].encode()
    assert digest(pub)==row['sha256'] and row['nonce']==cfg['nonces']['rock']
    public=pem.load_pem_public_key(pub)
    assert isinstance(public,rsa.RSAPublicKey) and public.key_size==3072
    b=store()
    assert not b.object_exists(ENV_KEY)
    secret=subprocess.check_output(['/usr/bin/security','find-generic-password','-s','rock-my_project',
              '-a',os.environ['USER'],'-w'],env=clean_env(),timeout=25).decode().strip()
    assert secret
    payload=json.dumps(transport().envelope(secret,pub,cfg['run_id'],row['nonce'])).encode()
    del secret
    (RUN/'handoff.intent').touch(exist_ok=False)
    b.put_object(ENV_KEY,payload,headers={'x-oss-forbid-overwrite':'true'})
    assert full_read(dict(key=ENV_KEY,sha256=digest(payload),bytes=len(payload)),True)[1]==payload
    write(RUN/'handoff.json',dict(names=['rock'],envelope_sha256=digest(payload),**ZERO))


def cleanup():
    b=store()
    if b.object_exists(ENV_KEY):
        b.delete_object(ENV_KEY)
    assert not b.object_exists(ENV_KEY)
    write(RUN/'cleanup.json',dict(remaining=0))


def status():
    tid=read(RUN/'task.json')['task_id']
    out=cli('task','get',tid)
    match=re.search(r'^\s*Status\s+(\S+)',re.sub(r'\x1b\[[0-9;]*m','',out),re.M)
    if not match:
        raise RuntimeError('Missing task status')
    state=match.group(1).upper()
    write(RUN/'platform.json',dict(status=state,task_id=tid))
    b=store()
    key=PREFIX_RUN+'status.json'
    if not b.object_exists(key):
        return state,{}
    obs=json.loads(b.get_object(key).read())
    assert obs['phase']==NAME and all(obs[k]==v for k,v in ZERO.items())
    write(RUN/'latest.json',obs)
    return state,obs


def watch():
    cfg=gate()
    last=None
    while True:
        try:
            platform,obs=status()
        except (RuntimeError,OSError,subprocess.TimeoutExpired) as error:
            print('poll warning',type(error).__name__,flush=True)
            time.sleep(5)
            continue
        shown=(platform,*(obs.get(k) for k in ('step','verified','remaining','status','error_type')))
        if shown!=last:
            print(shown,flush=True)
            last=shown
        if platform in TERMINAL:
            cleanup()
            return
        if obs.get('step')=='awaiting_credentials' and not (RUN/'handoff.intent').exists():
            transfer(cfg,obs)
        if obs.get('rock_credential_received') and not (RUN/'cleanup.json').exists():
            cleanup()
        time.sleep(4 if not obs.get('rock_credential_received') else 18)


def submit():
    gate()
    scope()
    assert not (RUN/'intent.json').exists()
    initial=read(PUBLIC/'credential_timeout.json')
    assert initial['status']=='FAILED' and not initial['handoff'] and initial['rock_attempts']==0
    assert not store().object_exists(SCOPE+'source32-ramp/rock-envelope.json')
    for tag in ('offline','bundled'):
        proof=read(WORK/(tag+'.json'))
        assert proof['tests']>=15 and proof['log_sha256']==digest((WORK/(tag+'.log')).read_bytes())
    checks=[]
    for args in (['queue','list'],['queue','show_quota'],['queue','jobs','--queue','nebula_dev','--status','RUNNING,QUEUING']):
        out=cli(*args,'--project','nebula_trial')
        if args[1]=='list':
            assert 'nebula_dev' in out
        checks.append(dict(query=args,sha256=digest(out.encode()),time=time.time()))
    existing=cli('task','list','--job_name',JOB,'--output','json','--silent','--nebula_project','nebula_trial')
    assert not existing.strip() or 'No tasks found' in existing or json.loads(existing)==[]
    args=['run','mdl','--nebula_project','nebula_trial','--queue','nebula_dev','--nebula_work_dir',str(BUNDLE),
          '--worker_count','1','--worker_cpu','12','--worker_gpu','0','--worker_memory','24576',
          '--algo_name','pytorch260','--sys_env',PIP_ENV,'--entry','worker.py','--job_name',JOB,'--max_failover_times','0']
    write(RUN/'intent.json',dict(resource_checks=checks,manifest=digest((BUNDLE/'manifest.json').read_bytes()),
                              start=time.time(),job=JOB,**ZERO))
    result=subprocess.run(['nebula-cli',*args],env=clean_env(),capture_output=True,text=True,timeout=240)
    ids=set(re.findall(r'\b[0-9a-f]{32}\b',result.stdout+'\n'+result.stderr))
    assert len(ids)==1,'Reconcile existing intent before continuing'
    info=dict(task_id=ids.pop(),exit_code=result.returncode)
    write(RUN/'task.json',info)
    print(info,flush=True)
    watch()


if __name__=='__main__':
    continuation()
    action=sys.argv[1]
    if action=='prepare':
        prepare()
        tests('bundled')
        gate()
    elif action in ('offline','bundled','postrun'):
        tests(action)
    elif action=='submit':
        submit()
    elif action=='watch':
        watch()
