from .lineage import *
from . import integration
import sys,shutil,time,uuid,urllib.parse
from ..phase2c_1b_seed42_r2_3_v2.control import (cli,store,PIP_ENV,TERMINAL,sign_transfer,transport,NAMES,
    check_engine_config,inspect,LABELS,replace,ROUTE,forensic_gate)
ENV={n:PREFIX_RUN+n+'-envelope.json' for n in NAMES}

def build():
    scope()
    require(not (RUN/'intent.json').exists())
    v2.build(BUNDLE)
    integration.wire(BUNDLE)
    shutil.copyfile(LOCAL/'bridge.py',BUNDLE/'bridge.py')
    shutil.copyfile(LOCAL/'test_bridge.py',BUNDLE/'test_bridge.py')
    shutil.copyfile(LOCAL/'test_replay.py',BUNDLE/'test_replay.py')
    shutil.copyfile(prior_run.PUBLIC/'grade_receipts.json',BUNDLE/'prior_grades.json')
    replace(BUNDLE/'test_seed42.py','evolve.run(Path.cwd()', 'evolve.legacy_preflight_fixture(Path.cwd()')
    write(PUBLIC/'authorization.json',dict(policy=AUTH,prior_delivery=DELIVERY,
          paid_submissions=1,first_action='round3_turn7_tool',spent=29847190,remaining=25152810,prior_round2_sha256=R2,reused_grade_count=8,
          repeat_preflight=False,repeat_grading=False,prior_commit=HEAD,stage=LOCAL.name))
    write(WORK/'tested_source.json',manifest())
    tests('offline')
    tests('bundled')

def manifest():
    return {str(p.relative_to(BUNDLE)):digest(p.read_bytes()) for p in sorted(BUNDLE.rglob('*'))
            if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}

def tests(tag):
    cwd=BUNDLE
    env=dict(clean_env(),ROUND2_FIXTURE=str(WORK/'round2.tar.gz'),PRIOR_WORKER=str(WORK/'worker.gz'),PYTHONPATH=os.pathsep.join(map(str,([v2.LOCAL] if tag=='offline' else [])+[cwd,cwd/'patched',WORK/'tools'])),
             S015_FIXTURE=str(v2.PUBLIC/'r2_s015_forensics.json'),FORENSIC_GATE=forensic_gate(),CALIBRATION=str(v2.PUBLIC/'qwen_wire_calibration.json'),ROUND1_FIXTURE=str(WORK/"round1.tar.gz"),BASELINE_FIXTURE=str(WORK/"baseline.tar.gz"),SQLITE326=str(WORK/'tools/libsqlite326.dylib'),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    # The submitted regression test used the old numeric count field.
    # Rehydrate only integers for that immutable fixture, never a message body.
    cal=read(v2.PUBLIC/'qwen_wire_calibration.json')
    if 'message_count' in cal['measurements'][0]:
        for r in cal['measurements']:
            assert type(r['message_count']) is int
            r['messages']=r.pop('message_count')
        write(WORK/'tools/calibration_fixture.json',cal)
        env['CALIBRATION']=str(WORK/'tools/calibration_fixture.json')
    file=(v2.LOCAL if tag=='offline' else cwd)/'test_seed42.py'
    p=subprocess.run([sys.executable,'-B','-P','-m','pytest','-v','-p','no:cacheprovider','--import-mode=importlib',str(file)]+([] if tag=='offline' else [str(cwd/'test_bridge.py'),str(cwd/'test_replay.py')]),
                      cwd=cwd,env=env,umask=0o077,capture_output=True,timeout=200)
    log=p.stdout+p.stderr
    (WORK/(tag+'.log')).write_bytes(log)
    if p.returncode:raise RuntimeError('Review '+tag+'.log')
    passed=re.findall(rb'::test_\S+ PASSED',log)
    assert len(passed)>=66 and (str(len(passed))+' passed').encode() in log
    proof=dict(tests=len(passed),log_sha256=digest(log),model_api_calls=0,api_tokens=0)
    write(WORK/(tag+'.json'),proof)
    print(tag,proof,flush=True)

def prepare():
    forensic_gate()
    scope()
    assert read(PUBLIC/'historical_integrity.json')['status']=='passed'
    cal=read(v2.PUBLIC/'qwen_wire_calibration.json')
    assert cal['source_sha256']==PRIOR_R1_V3_DELIVERY and cal['requests']==150 and cal['under_estimates']==0 and cal['min_ratio']>1
    assert not (RUN/'intent.json').exists()
    verify(read(PUBLIC/'authorization.json')['policy'])
    cfg_rows,split=selected()
    store_api=store()
    import oss2
    assert not list(oss2.ObjectIterator(store_api,prefix=SCOPE))
    route=read(ROUTE)
    assert route['credential']['type']=='macos_keychain' and route['provider']=='bailian'
    url=urllib.parse.urlsplit(route['base_url'])
    assert url.hostname.endswith('.aliyuncs.com') and url.scheme=='https' and not (url.query or url.username or url.fragment)
    user=next(x.split('=',1)[1].strip() for x in (Path.home()/'.nebulactl/config.ini').read_text().splitlines() if x.partition('=')[0].strip()=='user_id')
    assert user.isdigit()
    def get(k):
        assert k.startswith(PREFIX) and '..' not in k.split('/')
        return store_api.sign_url('GET',k,86400)
    def put(k,mime='application/octet-stream',immutable=False):
        headers={'Content-Type':mime}
        if immutable:headers['x-oss-forbid-overwrite']='true'
        return store_api.sign_url('PUT',k,86400,headers=headers)
    def point(k):
        return dict(put=put(k,immutable=True),get=get(k))
    cfg=dict(operation=NAME,run_id=uuid.uuid4().hex[:12],base_url=route['base_url'],rock_user_id=user,
         nonces={name:uuid.uuid4().hex for name in NAMES},envelope_get={n:get(k) for n,k in ENV.items()},
         hard_token_budget=LIMIT,model_calls_allowed=True,swe_cases=TRAIN+VAL,split=split,
         images={r['case']:r['image'] for r in cfg_rows},
         record_archives_get={r['record']['object_key']:get(r['record']['object_key']) for r in cfg_rows},
         round1_get=get(PREFIX+ROUND1_CHECKPOINT_SUFFIX),baseline_get=get(PREFIX+QUARANTINED_BASELINE_SUFFIX),
         grades={f's{i:03d}':dict(point(SCOPE+f'grades/s{i:03d}.bin'),ack=get(SCOPE+f'grade-acks/s{i:03d}.json')) for i in range(SLOTS)},
         rounds={k:dict(point(round_key(k)),ack=get(round_key(k)+'.ack')) for k in LABELS},
         status_put=put(PREFIX_RUN+'status.json','application/json'),results_put=put(PREFIX_RUN+'results.tar.gz'))
    cfg.update(prior_get=get(prior_run.KEY),prior_size=read(prior_run.PUBLIC/'delivery_archive.json')['bytes'])
    integration.sign_ack_paths(store_api,cfg,SCOPE)
    # No write or read capability for prior slots or the sealed parent checkpoint.
    cfg['rounds']['round-2']={}
    for i in range(32):cfg['grades'][f's{i:03d}']={}
    write(BUNDLE/'private-offline.json',cfg)
    write(BUNDLE/'private-transfer.json',sign_transfer(store_api,PREFIX_RUN))
    write(BUNDLE/'binding.json',{p.name:digest(p.read_bytes()) for p in BUNDLE.glob('private-*.json')})
    write(BUNDLE/'source-manifest.json',dict(files=manifest(),baseline_commit=HEAD))
    gate()

def round_key(label):
    assert label in LABELS
    return SCOPE+'checkpoints/'+label+'/evidence.tar.gz'

def gate():
    scope()
    for tag in ('offline','bundled'):
        proof=read(WORK/(tag+'.json'))
        assert proof['tests']>=66 and proof['log_sha256']==digest((WORK/(tag+'.log')).read_bytes())
    check_engine_config(BUNDLE)
    verify(read(BUNDLE/'authorization.json'))
    verify(read(PUBLIC/'authorization.json')['policy'])
    assert read(BUNDLE/'source-manifest.json')['files']==manifest()
    for f,h in prev.FROZEN.items():assert digest((BUNDLE/f).read_bytes())==h
    source=manifest()
    source.pop('binding.json')
    require(source==read(WORK/'tested_source.json'))
    assert read(BUNDLE/'binding.json')=={p.name:digest(p.read_bytes()) for p in BUNDLE.glob('private-*.json')}
    cfg=read(BUNDLE/'private-offline.json')
    assert set(cfg['grades'])=={f's{i:03d}' for i in range(SLOTS)} and set(cfg['rounds'])==set(LABELS)
    assert digest((WORK/'round1.tar.gz').read_bytes())==ROUND1_CHECKPOINT_SHA256
    assert cfg['swe_cases']==TRAIN+VAL and cfg['hard_token_budget']==LIMIT and set(cfg['envelope_get'])==set(NAMES)
    return cfg

def transfer(cfg,state):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    assert state['step']=='awaiting_credentials' and not state['model_key_read'] and time.time()-state['heartbeat_unix']<110
    loc=read(ROUTE)['credential']
    assert loc['type']=='macos_keychain'
    s=store()
    payload={}
    for n,(service,account) in dict(rock=('rock-my_project',os.environ['USER']),bailian=(loc['service'],loc['account'])).items():
        row=state['public_keys'][n]
        pub=row['pem'].encode()
        key=serialization.load_pem_public_key(pub)
        assert isinstance(key,rsa.RSAPublicKey) and key.key_size==3072 and digest(pub)==row['sha256']
        assert row['nonce']==cfg['nonces'][n] and not s.object_exists(ENV[n])
        value=subprocess.check_output(['/usr/bin/security','find-generic-password','-s',service,'-a',account,'-w'],env=clean_env(),timeout=30).decode().strip()
        assert value
        payload[n]=json.dumps(transport().envelope(value,pub,cfg['run_id'],row['nonce'])).encode()
        del value
    assert len({json.loads(raw)['public_key_sha256'] for raw in payload.values()})==2
    (RUN/'handoff.intent').touch(exist_ok=False)
    for n,raw in payload.items():
        s.put_object(ENV[n],raw,headers={'x-oss-forbid-overwrite':'true'})
        assert full_read(dict(key=ENV[n],sha256=digest(raw),bytes=len(raw)),True)[1]==raw
    write(RUN/'handoff.json',{k:digest(v) for k,v in payload.items()})

def cleanup():
    s=store()
    for k in ENV.values():
        if s.object_exists(k):s.delete_object(k)
        assert not s.object_exists(k)
    write(RUN/'cleanup.json',dict(remaining=0))

def status():
    tid=read(RUN/'task.json')['task_id']
    out=cli('task','get',tid)
    m=re.search(r'^\s*Status\s+(\S+)',re.sub(r'\x1b\[[0-9;]*m','',out),re.M)
    if not m:raise RuntimeError('Platform poll')
    platform=m.group(1).upper()
    write(RUN/'platform.json',dict(status=platform,task_id=tid))
    s=store()
    key=PREFIX_RUN+'status.json'
    if not s.object_exists(key):return platform,{}
    obs=json.loads(s.get_object(key).read())
    assert obs['phase']==NAME
    write(RUN/'latest.json',obs)
    return platform,obs

def watch():
    cfg=gate()
    while True:
        try:platform,obs=status()
        except (OSError,RuntimeError):
            time.sleep(15)
            continue
        print(platform,obs.get('step'),obs.get('api_tokens'),flush=True)
        if platform in TERMINAL:
            cleanup()
            return
        if obs.get('step')=='awaiting_credentials' and not (RUN/'handoff.intent').exists():transfer(cfg,obs)
        if obs.get('rock_credential_received'):
            if not (RUN/'cleanup.json').exists():cleanup()
            return
        time.sleep(12)

def submit():
    gate()
    assert not (RUN/'intent.json').exists()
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
    write(RUN/'intent.json',dict(resource_checks=checks,manifest=digest((BUNDLE/'source-manifest.json').read_bytes()),
                              start=time.time(),job=JOB))
    result=subprocess.run(['nebula-cli',*args],env=clean_env(),capture_output=True,text=True,timeout=240)
    ids=set(re.findall(r'\b[0-9a-f]{32}\b',result.stdout+'\n'+result.stderr))
    assert len(ids)==1,'Reconcile existing intent before continuing'
    info=dict(task_id=ids.pop(),exit_code=result.returncode)
    write(RUN/'task.json',info)
    print(info,flush=True)
    watch()




def launch():
    receipt=read(prior_run.PUBLIC/'cloud_ack_smoke.json')
    require(receipt['status']=='SUCCESS' and receipt['verified_acks']==7 and receipt['result']['passed'])
    require(receipt['code']['cloud_ack.py']==digest((BUNDLE/'cloud_ack.py').read_bytes()))
    require(read(WORK/'bundled.json')['tests']>read(WORK/'offline.json')['tests'])
    require(not (RUN/'intent.json').exists())
    prepare()
    submit()

if __name__=='__main__':
    {'build':build,'launch':launch,'watch':watch,'status':lambda:print(status()[0])}[sys.argv[1]]()
