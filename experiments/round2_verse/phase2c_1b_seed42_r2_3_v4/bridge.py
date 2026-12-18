"""Resume R3 by replaying the exact pre-error prefix, once, on the trusted host."""
import gzip,io,tarfile
from evolve import *
from cloud_ack import request,require,verify as verify_blob
from meter import collect_sse
from phase2b_rev8_resume.codec import ALIASES
from phase2b_rev8_resume.visibility import scalar_feedback

DELIVERY='ad5b2e73f9d75ee49bece4549cb54bce342999f23e71a714559aa7946c01ec32'
WORKER='ef46556b1f226722fd16a9ff1509502708d46ae520305896a3a1f1c5d13be2eb'
R2='ae8018ea65a7acac8477b305e4157e9b1253e1c1ef8b3155f5ef1e5686373b2c'
G2='9f4b26d2d850fd1a4f55405ef6b93aa1917babf71a57e79251f2bbecb5c778d7'
TREE='466571f79e78ce5a54ab7505b04a097c5cc1de31af12156f1098fad60389a46b'

def download(cfg):
    with request(cfg['prior_get']) as r:
        data=r.read(cfg['prior_size']+1)
    require(digest(data)==DELIVERY)
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)),mode='r:') as t:
        return (t.extractfile('worker/results.tar.gz').read(),
                t.extractfile('round-2/evidence.tar.gz').read())

def restore_segment(root,out,raw):
    from verse.runtime import swe_judge as judge
    require(digest(raw)==WORKER)
    receipts=read(root/'prior_grades.json')
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw)),mode='r:') as t:
        def data(n):return t.extractfile('output/'+n).read()
        def item(n):return json.loads(data(n+'.json'))
        roles,=[n[7:-5] for n in t.getnames() if n.startswith('output/e/r3-') and n.endswith('/roles.private.json')]
        base=roles.rsplit('/',1)[0]+'/actors/'
        prior=item(roles)
        pid=isolation_check(prior,prior[0]['host_pid_namespace'])
        require(pid['roles']=={'optimizer':1,'executor':8} and not pid['conflicts'])
        actor=item(base+'0001-optimizer/output/actor_result')
        require(not actor['submitted'] and actor['turns']==13)
        require(len(receipts)==8)
        answers={}
        for i in range(2,10):
            prefix=base+f'{i:04d}-executor/'
            ep=item(prefix+'inputs/episode')
            require(ep['expected_harness_tree_sha256']==TREE)
            image=ep['public_instance']['bound_image']
            answer=item(prefix+'output/actor_result')
            require(answer['status']=='completed' and image not in answers)
            answers[image]=answer
        rows=[]
        for i,receipt in enumerate(receipts,24):
            slot=f's{i:03d}'
            path='episodes/round-3/'+slot+'/'
            row=item(path+'decision')
            key=row['case']
            require(row['purpose']==receipt['purpose']=='probe' and receipt['slot']==slot==row['slot'])
            require(receipt['cli_verified'] and receipt['worker_confirmed'] and row['cleanup']=='verified')
            require(receipt['task_sha256']==digest(key.encode()) and row['normal_completion']==receipt['normal_completion'])
            meta=item(path+slot+'.receipt')
            log=data(path+slot+'.private.log')
            payload=data(path+slot+'.receipt.json')+b'\n'+log
            require(row['checkpoint']==receipt['checkpoint_sha256'])
            verify_blob(payload,dict(bytes=len(payload),sha256=row['checkpoint']),answers)
            answer=answers.pop(meta['image'])
            inst=judge._as_instance(item('private-records/'+key))
            require(meta['head']==inst['base_commit']==row['solver_head'])
            require(meta['patch_sha256']==digest(answer['patch'].encode())==receipt['patch_sha256'])
            require(meta['test_sha256']==digest(inst['test_patch'].encode()))
            script=judge._build_eval_script(inst,inst['FAIL_TO_PASS']+inst['PASS_TO_PASS'])
            require(digest(script.encode())==meta['script_sha256'] and digest(log)==receipt['log_sha256'])
            require(bool(judge._resolved_from_log(inst,log.decode(errors='replace')))==row['passed']==receipt['passed'])
            result=dict(task_id=key,passed=row['passed'],normal_completion=row['normal_completion'],completed=True)
            if i<27:
                require(key in TRAIN)
                result.update(agent_trace=answer['transcript'],agent_patch=answer['patch'])
            else:require(key in VAL)
            rows.append(result)
        require(not answers and {r['task_id'] for r in rows[3:]}==set(VAL))
        for n in [DB,'thinking_budget_preflight.json']:
            with (out/n).open('xb') as file:file.write(data(n))
        provider=out/'prior-provider'
        provider.mkdir(mode=0o700)
        for n in t.getnames():
            if n.startswith('output/provider/') and n!='output/provider/usage.json':
                require(Path(n).suffix in ('.json','.sse') and Path(n).parent.as_posix()=='output/provider')
                with (provider/Path(n).name).open('xb') as f:f.write(t.extractfile(n).read())
        require(len(list(provider.iterdir()))==2986)
        db=Ledger(out/DB,restore=True)
        usage=db.summary()
        require(db.db.execute('pragma integrity_check').fetchone()==('ok',))
        require(usage==item('ledger_summary') and usage['remaining']==25152810 and usage['model_api_calls']==1493)
        ids=[(rid,json.loads(m)) for rid,m in db.db.execute("select id,metadata from events where role='optimizer' order by rowid") if json.loads(m)['round']==3]
        require(len(ids)==13)
        wire=[]
        for rid,m in ids[:7]:
            body=data('provider/'+rid+'.json')
            require(digest(body)==m['wire_sha256'])
            result=collect_sse(io.BytesIO(data('provider/'+rid+'.sse')))
            require(result['usage']==m['usage'])
            wire.append((body,result))
        calls=[(i,c['name'],c['input']) for i,r in enumerate(actor['records'][:7],1)
               for c in r['response']['content'] if c.get('name') in Rev9ProbeFirewall.LIMITS]
        require([(i,n) for i,n,_ in calls]==[(3,'training_replay'),(4,'training_fix_probe'),
                (4,'training_fix_probe'),(5,'validation_aggregate'),(7,'training_fix_probe')])
        return db,Replay(wire,rows,calls,pid)

class Replay:
    def __init__(self,wire,rows,calls,pid):
        self.wire,self.rows,self.calls,self.pid=wire,rows,calls,pid
        self.turn=self.probes=0
        self.live=False
        self.failed=False

    def next_response(self,body):
        require(not self.failed and self.turn<7)
        expected,response=self.wire[self.turn]
        native=dict(body,model=MODELS['optimizer'],stream=True,stream_options={'include_usage':True})
        require(json.dumps(native,ensure_ascii=True).encode()==expected)
        self.turn+=1
        return response

    def probe(self,name,args,harness,execute):
        if self.live:return self.original(name,args,harness,execute)
        try:
            require(not self.failed and (self.turn,name,args)==self.calls[self.probes])
            require(not audit_harness(harness))
            if self.probes==4:
                require(self.turn==7 and self.ctx.db.summary()['model_api_calls']==1493)
                write(self.ctx.out/'replay.json',dict(parent=WORKER,round2=R2,prefix_responses=7,
                    cached_grade_slots=8,cached_probe_calls=4,prior_roles=self.pid,
                    pending_tool_turn=7,first_new_slot='s032',recomputed_calls=0))
                self.live=True
                return self.original(name,args,harness,execute)
            require(tree_manifest(harness)['tree_sha256']==TREE)
            if name=='validation_aggregate':
                require(not args and self.probes==3)
                value=scalar_feedback(metric_rows(self.rows[3:]),'swe')
            else:
                value=self.rows[self.probes]
                require(value['task_id']==args['task_id'] and not args.get('intervention'))
                # The three historical edit maps wrote exactly the same four files.
                require(set(args['edits'])=={'system_prompt.md','workflow.md','memory.md','tool_notes.md'})
                require(all((harness/k).read_bytes()==v.encode() for k,v in args['edits'].items()))
            self.probes+=1
            return value
        except Exception:
            self.failed=True
            self.ctx.broker.failed.set()
            raise

class ReplayBroker(Broker):
    def send(self,cap,body):
        self.check()
        replay=self.replay
        require(not replay.failed and self.round==3)
        if replay.live:return super().send(cap,body)
        require(self.role_for(cap)=='optimizer' and body['model'] in (ALIASES['optimizer'],'openai/'+ALIASES['optimizer']))
        with self.lock:
            result=replay.next_response(body)
            self.counts[cap]+=1
            return result

def restore_parent(ctx,raw):
    require(digest(raw)==R2)
    p=ctx.out/'checkpoints/round-2'
    require(inspect(raw,p)==28)
    receipt=read(p/'receipt.json')
    require(receipt['round']==2 and not receipt['admitted'] and receipt['validation_score']==.2)
    require(digest_tree(p/'h')==H0 and digest_tree(p/'g')==G2)
    info=read(p/'private_resume.json')
    require(info['history'][:-1]==ctx.resumed['history'] and info['traces']==ctx.resumed['traces'])
    require(info['serial']==24 and info['split_sha256']==SPLIT)
    ctx.parent=info

class ContinuedRun(Run):
    restored_rounds=2
    def save(self,path,record,restored=False):
        if record['round']==1:
            require(restored)
            return super().save(path,record,True)
        if record['round']==2:
            require(restored and record['g_sha256']==G2 and self.c.db.summary()['model_api_calls']==1493)
            self.prev_g=path/'g'
            self.history=self.c.parent['history']
            self.traces=self.c.parent['traces']
            self.confirmed.append(dict(label='round-2',sha256=R2,restored=True))
            write(self.c.out/'round2_restore.json',dict(restored=True,source_sha256=R2,recomputed_calls=0))
            return
        require(not restored and record['round']==3 and self.c.segment.live)
        return super().save(path,record,False)
    def open(self,h,g,n):
        require(n==3 and self.c.serial==32 and digest_tree(g)==G2 and digest_tree(h)==H0)
        super().open(h,g,n)
        replay=self.c.segment
        replay.original=self.source.probe
        replay.ctx=self.c
        self.source.probe=replay.probe
    def precommit(self,path,record):
        require(self.c.segment.live and self.c.segment.probes==4 and self.c.segment.turn==7)
        shutil.copyfile(self.c.out/'replay.json',path/'replay.json')
        shutil.copyfile(self.c.root/'prior_grades.json',self.folder/'prior_receipts.json')
        super().precommit(path,record)

def start(root,out,cfg,progress):
    verify(read(root/'authorization.json'))
    assert cfg['swe_cases']==TRAIN+VAL and set(cfg['rounds'])==set(LABELS)
    plan=read(root/'swe_source_plan.json')
    assert set(plan['cases'])==set(cfg['images'])==set(TRAIN+VAL)
    assert all(digest((root/f).read_bytes())==h for f,h in read(root/'frozen_hashes.json').items())
    assert cfg['hard_token_budget']==LIMIT and cfg['operation']==NAME
    raw,parent=download(cfg)
    db,segment=restore_segment(root,out,raw)
    del raw
    progress(step='recovered_ledger',**db.summary())
    ctx=runtime=None
    try:
        from phase2b_rev8_resume.codec import encode,ALIASES
        from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
        for role in MODELS:
            encode(role,ALIASES[role],dict(messages=[dict(role='user',content='schema')],tools=_EXECUTOR_TOOLS if role=='executor' else tools_for(role),max_tokens=4096))
        keys=receive(cfg,progress)
        progress(step='reuse_preflight')
        broker=ReplayBroker(db,cfg['base_url'],keys.pop('bailian'),out/'provider',lambda:False)
        broker.replay=segment
        probe=read(out/'thinking_budget_preflight.json')
        require(probe['confirmed']==133 and probe['thinking_budget']==THINK)
        for p in (out/'prior-provider').iterdir():
            p.rename(out/'provider'/p.name)
        (out/'prior-provider').rmdir()
        assert probe['passed'] and probe['confirmed']<=MICRO
        progress(step='adopt_baseline')
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
        with opener.open(cfg['baseline_get'],timeout=120) as r:base,private,proof=adopt(r.read(171779),out)
        write(out/'baseline_adoption.json',proof)
        records=restore_records(cfg,plan,TRAIN+VAL,out/'private-records')
        ctx=Context(root,out,cfg,API(keys.pop('rock'),cfg['rock_user_id'],min_start_interval=.8),records)
        ctx.base,ctx.private=base,private
        for k,r in ctx.records.items():
            assert r['instance_id']==(cfg['split']['seeds']['42']+cfg['split']['validation'])[(TRAIN+VAL).index(k)]
        ctx.db=db
        ctx.broker=broker
        with opener.open(cfg['round1_get'],timeout=120) as response:
            resume(ctx,response.read(275113))
        require(ctx.calls_before_restore==1493)
        restore_parent(ctx,parent)
        ctx.segment,ctx.serial=segment,32
        broker.allowed=lambda:probe['passed'] and proof['adopted'] and proof['source_sha256']==QUARANTINED_BASELINE_SHA256
        runtime=ContinuedRun(ctx,progress)
        runtime.execute()
        progress(step='round3_hard_stop')
    finally:
        if runtime:runtime.close()
        summary=db.summary()
        write(out/'ledger_summary.json',summary)
        db.db.execute('pragma wal_checkpoint(truncate)')
        db.db.close()
        if ctx:
            api=ctx.api
            try:
                n=cleared(api)
                write(out/'shutdown.json',dict(remaining_active_instances=n))
            finally:
                write(out/'registry.private.json',dict(experiments=api.all_experiments,created=api.created,
                      starts=api.start_times,attempts=api.startup_attempts,stop_errors=api.stop_errors))
        progress(**summary)
