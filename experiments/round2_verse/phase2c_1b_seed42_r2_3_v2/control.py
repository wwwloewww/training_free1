"""CPU-only submission, dual key handoff, and independent checkpoint acknowledgements."""
import time,sys,shutil,uuid,urllib.parse
from .history import *
from .checkpoints import inspect, LABELS
from ..phase2c_1.control import cli,store,PIP_ENV,TERMINAL
from ..phase2b_rev12.prepare_zero import copy_snapshot
from ..phase2c_0.common import sign_transfer
from ..phase2c_p3_rock_hardening_v14.envelopes import transport,NAMES
from ..phase2c_p3_rock_hardening_v14.control import check_engine_config

RUN=WORK/'seed42'
BUNDLE=RUN/'bundle'
JOB='trainingfree1-2c1b-seed42-r2-3-v2'
PREFIX_RUN=SCOPE+'seed42/'
ENV={n:PREFIX_RUN+n+'-envelope.json' for n in NAMES}
ROUTE=Path.home()/'Documents/agentrsi/idea-new/.local/bailian.json'
FILES='rock_session durable rock_api loop_guard contract trace_view adoption lifetimes transactions backend evolve meter checkpoints test_seed42'.split()

def replace(p,old,new):
    src=p.read_text()
    assert src.count(old)==1,old
    p.write_text(src.replace(old,new))

from .wrapper import build_executor

def forensic_gate():
    p=PUBLIC/'v4_s006_repetition_forensics.json'
    assert digest(p.read_bytes())==FORENSICS and read(p)['proceed']
    f=PUBLIC/'r2_s015_forensics.json'
    assert digest(f.read_bytes())==S015 and read(f)['cloud_authorized_by_gate']
    assert digest((PUBLIC/'s015_rock_crosscheck.json').read_bytes())==read(f)['crosscheck_sha256']
    return str(p)

def build(b):
    forensic_gate()
    b.mkdir(mode=0o700,parents=True,exist_ok=True)
    assert not (RUN/'intent.json').exists()
    mask=os.umask(0o022)
    try:
        copy_snapshot(SNAP.parent,b)
        for f,h in prev.FROZEN.items():assert digest((b/f).read_bytes())==h
        for n in FILES:shutil.copyfile(LOCAL/(n+'.py'),b/(n+'.py'))
        build_executor(b)
        for n in ('audit',):
            shutil.copyfile(LOCAL.parent/'phase2c_1'/(n+'.py'),b/(n+'.py'))
        (b/'policy.py').write_text("AUTH=dict(lifetime_grace_seconds=30,lifetime_poll_seconds=3,cleanup_seconds=180)\n")
        shutil.copyfile(LOCAL.parent/prev.NAME/'envelopes.py',b/'envelopes.py')
        replace(b/'envelopes.py','time.monotonic() + 360','time.monotonic() + 1800')
        setup=b/'setup_rootless.py'
        replace(setup,"'--isolation=chroot','--network=host'","'--isolation=oci','--network=none'")
        marker="        info=json.loads(pod('nonroot_engine_info'"
        replace(setup,marker,"""        conf=ROOT/'containers-stage1a.conf'
        assert not conf.is_symlink()
        conf.chmod(0o644)
        summary['engine_config_mode']=format(conf.stat().st_mode & 0o777,'04o')
        call('engine_config_readable',['runuser','-u',username,'--','test','-r',str(conf)])
"""+marker)
        replace(b/'phase2b_rev8_resume/runtime.py',"'HF_HUB_OFFLINE=1'", "'T2E_EPISODE_WALL_S=3300','-e','HF_HUB_OFFLINE=1'")
        actor=b/'phase2b_rev8_resume/rev12_actor.py'
        coord=actor.with_name('rev12_coordinator.py')
        replace(actor,'def main():','def main():\n    started_ns=time.monotonic_ns()')
        helper="""def persist_start(folder,identity,started):
    data={k:identity[k] for k in ('role','uid','pid','visible_pids','pid_namespace')}
    data['container_started_monotonic_ns']=started
    temp=folder/'actor_start.tmp'
    with temp.open('x') as f:
        json.dump(data,f)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(folder/'actor_start.json')

"""
        replace(actor,'def main():',helper+'def main():')
        marker="    result={'identity':identity"
        replace(actor,marker,"    persist_start(Path('/output'),identity,started_ns)\n"+marker)
        last="        Path('/output/actor_result.json').write_text"
        replace(actor,last,"""        times=dict(container_started_monotonic_ns=started_ns,container_exited_monotonic_ns=time.monotonic_ns())
        identity.update(times)
        result.update(times)
"""+last)
        save="                self.records.append(record)"
        replace(coord,save,"""                record.update(host_started_monotonic_ns=lifecycle['started_monotonic_ns'],
                              host_exited_monotonic_ns=lifecycle['exited_monotonic_ns'])
                start_file=output/'actor_start.json'
                record['start_receipt']=json.loads(start_file.read_text()) if start_file.is_file() else None
                for field in ('container_started_monotonic_ns','container_exited_monotonic_ns'):
                    record[field]=result.get(field) if result else None
"""+save)
        src=(LOCAL.parent/'phase2c_0/worker.py').read_text()
        src=src[:src.index("        if operation == 'id110_sources':")]+"""        assert operation=='phase2c_1b_seed42_r2_3_v2'
        os.umask(0o022)
        engine_setup()
        from evolve import run
        run(root,output,cfg,progress)
"""+src[src.index('        code = 0'):]
        src=src.replace("        with lock:\n            payload = json.dumps", """        with lock:
            usage=output/'provider/usage.json'
            if usage.is_file():
                state.update(read(usage))
            payload = json.dumps""")
        src=src.replace("'phase': '2C-0'","'phase': operation").replace("cfg['model_calls_allowed'] is False and cfg['hard_token_budget'] == 0","cfg['model_calls_allowed'] is True and cfg['hard_token_budget'] == 55000000")
        src=src.replace("(output / 'failure.private.log').write_text(traceback.format_exc())","write(output/'failure.json',[dict(file=Path(f.filename).name,line=f.lineno,function=f.name) for f in traceback.extract_tb(error.__traceback__)])")
        src=src.replace('        put(cfg[\'status_put\'], payload, \'application/json\')',"""        for attempt in range(5):
            try:
                put(cfg['status_put'],payload,'application/json')
                return
            except OSError:
                if attempt==4:raise
                time.sleep(2)""")
        (b/'worker.py').write_text(src)
        records=read(b/'swe_source_plan.json')['cases']
        write(b/'swe_source_plan.json',dict(cases={k:records[k] for k in TRAIN+VAL}))
        (b/'swe_slice_plan.json').unlink()
        write(b/'authorization.json',AUTH)
        write(b/'frozen_hashes.json',prev.FROZEN)
    finally:os.umask(mask)
    check_engine_config(b)

def manifest():
    return {str(p.relative_to(BUNDLE)):digest(p.read_bytes()) for p in sorted(BUNDLE.rglob('*'))
            if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}

def tests(tag):
    cwd=BUNDLE
    env=dict(clean_env(),PYTHONPATH=os.pathsep.join(map(str,([LOCAL] if tag=='offline' else [])+[cwd,cwd/'patched',WORK/'tools'])),
             S015_FIXTURE=str(PUBLIC/'r2_s015_forensics.json'),FORENSIC_GATE=forensic_gate(),CALIBRATION=str(PUBLIC/'qwen_wire_calibration.json'),ROUND1_FIXTURE=str(WORK/"round1.tar.gz"),BASELINE_FIXTURE=str(WORK/"baseline.tar.gz"),SQLITE326=str(WORK/'tools/libsqlite326.dylib'),PYTEST_DISABLE_PLUGIN_AUTOLOAD='1')
    # The submitted regression test used the old numeric count field.
    # Rehydrate only integers for that immutable fixture, never a message body.
    cal=read(PUBLIC/'qwen_wire_calibration.json')
    if 'message_count' in cal['measurements'][0]:
        for r in cal['measurements']:
            assert type(r['message_count']) is int
            r['messages']=r.pop('message_count')
        write(WORK/'tools/calibration_fixture.json',cal)
        env['CALIBRATION']=str(WORK/'tools/calibration_fixture.json')
    file=(LOCAL if tag=='offline' else cwd)/'test_seed42.py'
    p=subprocess.run([sys.executable,'-B','-m','pytest','-v','-p','no:cacheprovider','--import-mode=importlib',str(file)],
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
    cal=read(PUBLIC/'qwen_wire_calibration.json')
    assert cal['source_sha256']==PRIOR_R1_V3_DELIVERY and cal['requests']==150 and cal['under_estimates']==0 and cal['min_ratio']>1
    assert not (RUN/'intent.json').exists()
    verify(read(PUBLIC/'authorization.json'))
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
    write(BUNDLE/'private-offline.json',cfg)
    write(BUNDLE/'private-transfer.json',sign_transfer(store_api,PREFIX_RUN))
    write(BUNDLE/'binding.json',{p.name:digest(p.read_bytes()) for p in BUNDLE.glob('private-*.json')})
    write(BUNDLE/'source-manifest.json',dict(files=manifest(),baseline_commit=BASELINE))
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
    verify(read(PUBLIC/'authorization.json'))
    assert read(BUNDLE/'source-manifest.json')['files']==manifest()
    for f,h in prev.FROZEN.items():assert digest((BUNDLE/f).read_bytes())==h
    for n in FILES:assert (LOCAL/(n+'.py')).read_bytes()==(BUNDLE/(n+'.py')).read_bytes()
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

def ack(point):
    key=round_key(point['label'])
    _,raw=full_read(dict(point,key=key),True)
    assert inspect(raw)==point['members']
    s=store()
    if not s.object_exists(key+'.ack'):
        s.put_object(key+'.ack',json.dumps(point).encode(),headers={'x-oss-forbid-overwrite':'true'})
    assert json.loads(s.get_object(key+'.ack').read())==point
    write(RUN/(point['label']+'.json'),point)
    print('CLI verified',point,flush=True)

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

def grade_acks(cfg):
    import oss2
    s=store()
    for obj in oss2.ObjectIterator(s,prefix=SCOPE+'grades/'):
        slot=Path(obj.key).stem
        assert slot in cfg['grades'] and obj.key==SCOPE+'grades/'+slot+'.bin'
        proof=RUN/(slot+'.json')
        if proof.exists():continue
        h,data=full_read(dict(key=obj.key,bytes=obj.size),True)
        raw,log=data.split(b'\n',1)
        meta=json.loads(raw)
        assert meta['image'] in cfg['images'].values() and re.fullmatch('[0-9a-f]{40}',meta['head'])
        assert digest(log)==meta['log_sha256']
        st=meta['streams']
        n=st['stdout_bytes']
        assert log[n:n+1]==b'\n'
        for k,v in [('stdout',log[:n]),('stderr',log[n+1:])]:
            assert len(v)==st[k+'_bytes'] and digest(v)==st[k+'_sha256']
        key=SCOPE+'grade-acks/'+slot+'.json'
        ack_data=dict(sha256=h,bytes=len(data))
        if not s.object_exists(key):
            s.put_object(key,json.dumps(ack_data).encode(),headers={'x-oss-forbid-overwrite':'true'})
        assert json.loads(s.get_object(key).read())==ack_data
        write(proof,ack_data)
        print('CLI grade verified',slot,flush=True)

def watch():
    cfg=gate()
    last=None
    while True:
        try:platform,obs=status()
        except Exception as e:
            if isinstance(e,AssertionError):raise
            print('poll issue',type(e).__name__,flush=True)
            # A platform status outage must not starve independent OSS ACKs.
            if (RUN/'cleanup.json').exists():
                try:
                    obs=json.loads(store().get_object(PREFIX_RUN+'status.json').read())
                    assert obs['phase']==NAME
                    write(RUN/'latest.json',obs)
                    if obs.get('step')=='waiting_cli' and not (RUN/(obs['checkpoint']['label']+'.json')).exists():ack(obs['checkpoint'])
                    grade_acks(cfg)
                except AssertionError:raise
                except Exception as exc:print('CLI poll issue',type(exc).__name__,flush=True)
            time.sleep(8)
            continue
        shown=(platform,*(obs.get(k) for k in ('step','active_round','model_api_calls','api_tokens','error_type')))
        if last!=shown:
            print(shown,flush=True)
            last=shown
        if platform in TERMINAL:
            cleanup()
            return
        if obs.get('step')=='awaiting_credentials' and not (RUN/'handoff.intent').exists():transfer(cfg,obs)
        if obs.get('rock_credential_received') and not (RUN/'cleanup.json').exists():cleanup()
        if obs.get('step')=='waiting_cli' and not (RUN/(obs['checkpoint']['label']+'.json')).exists():ack(obs['checkpoint'])
        if (RUN/'cleanup.json').exists():
            try:grade_acks(cfg)
            except AssertionError:raise
            except Exception as e:print('CLI poll issue',type(e).__name__,flush=True)
        time.sleep(7)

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



if __name__=='__main__':
    action=sys.argv[1]
    if action=='build':
        build(BUNDLE)
        tests('offline')
        tests('bundled')
    elif action=='submit':
        prepare()
        submit()
    elif action=='watch':watch()
