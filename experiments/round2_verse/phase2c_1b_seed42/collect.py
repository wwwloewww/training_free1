"""Controller verification. Never execute candidate code or publish private evidence."""
from .control import *
from .checkpoints import restore
from .transactions import digest_tree
from ..phase2c_1.audit import security_audit,contamination_audit
from ..phase2c_1.rock_api import RockAPI
from ..phase2b_rev8_resume.native_streaming import collect_sse
from ..phase2c_p3_rock_hardening_v14.deliver import public_check,CREDENTIAL,SECRET
import sqlite3,contextlib,tempfile
from collections import Counter

def platform():
    tid=read(RUN/'task.json')['task_id']
    row,=json.loads(cli('task','list','--job_name',JOB,'--output','json','--silent','--nebula_project','nebula_trial'))
    assert row['task_id']==tid and row['job_name']==JOB
    status=row['status'].upper()
    if status=='SUCCESSFUL':status='SUCCESS'
    assert status in TERMINAL and read(RUN/'platform.json')['status']==status
    info=json.loads(cli('task','get',tid,'-e','--output','json','--nebula_project','nebula_trial'))
    cfg=info['task_submit']['submit_job_config']
    assert cfg['algo_name']=='pytorch260' and cfg['scheduler_queue']=='nebula_dev' and cfg['script']=='worker.py'
    assert cfg['max_failover_times']==0 and int(info['application']['workerNum'])==1
    assert all(cfg['worker'][k]==v for k,v in dict(cpu_cores=12,gpu_cores=0,memory_m=24576,instance_num=1).items())
    assert all(v in cfg['sys_env'] for v in PIP_ENV.split(','))
    return dict(task_id=tid,status=status,seconds=row['duration'],cpu=12,gpu=0,queue='nebula_dev')

def worker():
    obs=read(RUN/'latest.json')
    assert obs['terminal']
    proof=dict(obs['artifact'],key=PREFIX_RUN+'results.tar.gz',kind=NAME,layout='output')
    _,raw=full_read(proof,True)
    assert members(raw,proof)==proof['members']
    return raw,proof

def terminal(reg,cfg):
    if not reg['experiments']:return []
    secret=subprocess.check_output(['/usr/bin/security','find-generic-password','-s','rock-my_project','-a',
              os.environ['USER'],'-w'],env=clean_env(),timeout=30).decode().strip()
    api=RockAPI(secret,cfg['rock_user_id'])
    api.submitted.update(reg['starts'])
    api.created.update(reg['created'])
    assert len(set(api.created.values()))==len(api.created)
    def one(exp):
        assert re.fullmatch('p2c1b42-'+cfg['run_id']+'-[0-9a-f]{12}-[1-5]',exp)
        sid=api.created.get(exp)
        for i in range(8):
            try:
                items=api.list_active(exp)
                row=dict(experiment_sha256=digest(exp.encode()),remaining_active_instances=0)
                if sid:
                    s=api.status(sid)
                    assert (s['namespace'],s['sandboxId'],s['experimentId'])==('my_project',sid,exp)
                    if s['state'] not in api.TERMINAL or s['isAlive'] is not False or items:
                        api.close_experiment(exp)
                        continue
                    row.update(alive=False,state=s['state'],status_sha256=digest(json.dumps(s,sort_keys=True).encode()))
                assert not items
                return row
            except (RuntimeError,TimeoutError):
                time.sleep(3+i)
        raise RuntimeError('No verified shutdown')
    with ThreadPoolExecutor(4) as pool:return list(pool.map(one,reg['experiments']))

class Evidence:
    def __init__(self,t):
        import threading
        self.lock=threading.Lock()
        self.t=t
        self.names=set(t.getnames())
    def has(self,f):return 'output/'+f in self.names
    def data(self,f):
        with self.lock:return self.t.extractfile('output/'+f).read()
    def item(self,f):return json.loads(self.data(f+'.json'))
    def records(self):
        result={}
        for case,detail in read(BUNDLE/'swe_source_plan.json')['cases'].items():
            if self.has('private-records/'+case+'.json'):
                value=self.item('private-records/'+case)
                assert digest(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())==detail['source_record_canonical_sha256']
                result[case]=value
        return result

def gate0(e,cfg,records):
    if not e.has('gate0_shared_val3_audit.json'):return dict(status='not_entered',passed=False,rows=[])
    doc=e.item('gate0_shared_val3_audit')
    assert doc['model_api_calls']==doc['api_tokens']==0
    assert [r['case'] for r in doc['rows']]==GATE
    for r in doc['rows']:
        a=r.pop('attempts')
        r['attempt_count']=len(a)
        r['startup_outcomes']=[x['outcome'] for x in a]
        assert 0<=len(a)<=5
        if r['head_equal']:assert r['head']==records[r['case']]['base_commit']==r['base_commit']
        if r['digest_verified']:assert r['image_digest']==cfg['images'][r['case']].split('@')[1]
        if r['isolated']:isolation(r['isolation'])
        if r['rw']:assert r['readback_sha256']==digest(digest((r['case']+cfg['run_id']).encode()).encode())
    assert doc['passed']==(doc['remaining_active_instances']==0 and all(all(r[k] for k in ('rw','isolated','head_equal','closed','digest_verified')) for r in doc['rows']))
    return doc

def isolation(i):
    assert i==dict(uid=65534,gid=65534,no_new_privs=1,capabilities=0,interfaces=['lo'],routes=0,probe_sha256=i['probe_sha256'])

def ledger(e):
    if not e.has(DB):
        assert e.item('worker_summary')['model_api_calls']==0
        return dict(model_api_calls=0,api_tokens=0,roles={k:dict(calls=0,tokens=0) for k in MODELS},remaining=LIMIT,retained=0,
                    unknown_requests=0,bound_violations=0,cache_rate=None,sdk_retries=0,automatic_retries=0,http_429=0,errors=0),[]
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        path=Path(d)/DB
        path.write_bytes(e.data(DB))
        with contextlib.closing(sqlite3.connect('file:'+str(path)+'?immutable=1',uri=True)) as db:
            assert db.execute('pragma integrity_check').fetchone()==('ok',)
            assert json.loads(db.execute('select policy from settings').fetchone()[0])==AUTH
            rows=db.execute('select * from events order by rowid').fetchall()
    result=e.item('ledger_summary')
    events=[]
    balance=[]
    for rid,stage,role,model,bound,used,state,meta in rows:
        m=json.loads(meta)
        assert stage==NAME and model==MODELS[role] and m['round'] in range(4)
        assert m['sdk_retries']==m['automatic_retries']==0
        body=e.data('provider/'+rid+'.json')
        assert digest(body)==m['wire_sha256']
        req=json.loads(body)
        assert req['model']==model and req['temperature']==0 and req['enable_thinking'] is True
        assert not any(x['function']['name']=='store_diff' for x in req.get('tools',[]))
        balance.append((m['reserved_unix'],bound))
        if state=='settled':
            resp=collect_sse(io.BytesIO(e.data('provider/'+rid+'.sse')))
            assert resp['usage']==m['usage'] and used==resp['usage']['total_tokens']<=bound
            balance.append((m['settled_unix'],used-bound))
        events.append(dict(round=m['round'],role=role,used=used or 0,state=state,bound=bound))
    current=peak=0
    for _,delta in sorted(balance):
        current+=delta
        peak=max(current,peak)
    assert peak<=LIMIT
    assert sum(x['used'] for x in events)==result['api_tokens'] and len(events)==result['model_api_calls']
    for role,v in result['roles'].items():
        rows=[x for x in events if x['role']==role]
        assert v==dict(calls=len(rows),tokens=sum(x['used'] for x in rows))
    errors=e.item('provider/failures') if e.has('provider/failures.json') else []
    result.update(http_429=sum(x['http']==429 for x in errors),errors=len(errors),peak_reserved_plus_used=peak,
                  http_402=sum(x['budget_402'] for x in errors),failure_types=dict(Counter(x['error'] for x in errors)))
    return result,events

def grades(e,records,cfg,reg):
    sys.path.insert(0,str(BUNDLE/'patched'))
    from verse.runtime import swe_judge as judge
    import oss2
    keys={r.key for r in oss2.ObjectIterator(store(),prefix=SCOPE+'grades/')}
    def one(name):
        prefix=name[:-len('decision.json')].removeprefix('output/')
        row=e.item(prefix+'decision')
        if 'checkpoint' not in row:return None
        slot=row['slot']
        k=row['case']
        stem=prefix+slot
        receipt=e.data(stem+'.receipt.json')
        proof=json.loads(receipt)
        log=e.data(stem+'.private.log')
        streams=proof['streams']
        n=streams['stdout_bytes']
        assert log[n:n+1]==b'\n' and digest(log[:n])==streams['stdout_sha256']
        assert len(log[n+1:])==streams['stderr_bytes'] and digest(log[n+1:])==streams['stderr_sha256']
        assert proof['log_sha256']==digest(log)
        key=SCOPE+'grades/'+slot+'.bin'
        payload=receipt+b'\n'+log
        assert row['checkpoint']==digest(payload) and key in keys
        assert full_read(dict(key=key,bytes=len(payload),sha256=digest(payload)),True)[1]==payload
        instance=judge._as_instance(records[k])
        assert row['solver_head']==proof['head']==instance['base_commit']
        assert proof['image']==cfg['images'][k] and proof['test_sha256']==digest(instance['test_patch'].encode())
        assert proof['script_sha256']==digest(judge._build_eval_script(instance,instance['FAIL_TO_PASS']+instance['PASS_TO_PASS']).encode())
        for role in ('solver','grader'):
            isolation(row[role+'_isolation'])
            attempts=row[role+'_attempts']
            assert 1<=len(attempts)<=5 and attempts[-1]['outcome']=='running'
            assert all(r['reclaimed_verified_zero'] for r in attempts[:-1])
        assert reg['created'][row['solver_attempts'][-1]['experiment']]!=reg['created'][row['grader_attempts'][-1]['experiment']]
        if 'passed' in row:assert bool(judge._resolved_from_log(instance,log.decode()))==row['passed']
        return dict(stage=prefix.split('/')[1],slot=slot,partition='train' if k in TRAIN else 'shared_validation',
                task_sha256=digest(k.encode()),checkpoint_sha256=row['checkpoint'],passed=row.get('passed'),
                log_sha256=digest(log),patch_sha256=proof['patch_sha256'],cleanup=row['cleanup'])
    with ThreadPoolExecutor(4) as pool:
        receipts=[x for x in pool.map(one,sorted(n for n in e.names if n.endswith('/decision.json') and n.startswith('output/episodes/'))) if x]
    assert len(receipts)==len(keys)
    return receipts

def checkpoints(e,records,events):
    from .checkpoints import changes
    blobs=[]
    results=[]
    prior=None
    base_uri='oss://'+BUCKET+'/'
    with tempfile.TemporaryDirectory(dir=WORK) as d:
        root=Path(d)
        for i,label in enumerate(LABELS):
            p=RUN/(label+'.json')
            if not p.exists():break
            proof=read(p)
            key=round_key(label)
            assert proof['label']==label
            _,raw=full_read(dict(proof,key=key),True)
            assert inspect(raw)==proof['members']
            assert json.loads(store().get_object(key+'.ack').read())==proof
            blobs.append((label,raw,proof['sha256']))
        if blobs:restore(blobs,root,root/DB)
        for i,(label,raw,h) in enumerate(blobs):
            f=root/label
            for item in ('metrics.json','receipt.json','g_r.diff','private_resume.json',DB):
                assert e.data('commits/'+label+'/'+item)==(f/item).read_bytes()
            m=read(f/'metrics.json')
            r=read(f/'receipt.json')
            prior_info=read(f/'private_resume.json')
            assert r['round']==m['round']==i
            assert r['lineage']['seed']==42 and r['lineage']['split_sha256']==selected()[1]['lineage_sha256']
            assert r['lineage']['h0_sha256']==digest_tree(root/'baseline/h') and r['lineage']['g0_sha256']==digest_tree(root/'baseline/g')
            assert not security_audit(f/'g',validation_ids=VAL+[records[k]['instance_id'] for k in VAL],
                banned_answers=[x[n] for x in records.values() for n in ('patch','test_patch')])
            assert not r['security_issues'] and r['contamination']==contamination_audit(f/'g',training_ids=TRAIN+[records[k]['instance_id'] for k in TRAIN])
            diff=changes((prior or f)/'g',f/'g',root/'verify.diff')
            assert all(m[k]==v for k,v in diff.items()) and (root/'verify.diff').read_bytes()==(f/'g_r.diff').read_bytes()
            calls=[x for x in events if x['round']==i]
            assert m['calls']==len(calls) and m['tokens']==sum(x['used'] for x in calls)
            assert m['total']['api_tokens']==sum(x['used'] for x in events if x['round']<=i)
            for partition in ('train','validation'):
                a=prior_info['results'][partition]
                assert len(a)==5 and all(type(v)==bool for v in a) and sum(a)==m[partition+'_passed']
            score=m['validation_passed']/5
            if i:
                old=read(prior/'receipt.json')
                assert r['candidate_score']==score and r['prior_score']==old['validation_score']
                assert r['admitted'] is (score>r['prior_score']) and r['validation_score']==max(score,r['prior_score'])
                if not r['admitted']:assert r['h_sha256']==old['h_sha256']
            else:assert r['baseline_train_score']==m['train_passed']/5 and r['baseline_val_score']==score
            results.append(dict(label=label,round=i,admitted=r.get('admitted'),train_passed=m['train_passed'],
                validation_passed=m['validation_passed'],retained_validation_score=r['validation_score'],
                h_sha256=r['h_sha256'],g_sha256=r['g_sha256'],hard_audit='passed',contamination=r['contamination'],
                calls=m['calls'],tokens=m['tokens'],seconds=m['seconds'],checkpoint_sha256=h,**diff))
            prior=f
    ready=len(results)==4
    manifest=dict(round3_available=ready,continuation_authorized=False,seed=42,split_sha256=SPLIT,
        verified_labels=[x[0] for x in blobs],restore_verified=bool(blobs),recomputed_calls=0,
        checkpoints=[dict(uri=base_uri+round_key(n),sha256=h) for n,raw,h in blobs],
        round3_uri=base_uri+round_key('round-3') if ready else None,
        round3_sha256=results[3]['checkpoint_sha256'] if ready else None,
        h3_sha256=results[3]['h_sha256'] if ready else None,g3_sha256=results[3]['g_sha256'] if ready else None,
        estimated_rounds4_6_tokens=sum(r['tokens'] for r in results[1:]) if ready else None,
        estimated_rounds4_6_seconds=round(sum(r['seconds'] for r in results[1:])) if ready else None)
    return results,manifest

def collect():
    cfg=gate()
    job=platform()
    raw,proof=worker()
    print('worker verified',job,proof['members'],flush=True)
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        e=Evidence(t)
        state=e.item('worker_summary')
        assert state['phase']==NAME and state['operation']==NAME
        assert (job['status']=='SUCCESS')==(state['exit_code']==0)
        assert digest(e.data('reviewed-source-manifest.json'))==read(RUN/'intent.json')['manifest']
        reg=e.item('registry.private') if e.has('registry.private.json') else dict(experiments=[],created={},attempts=[])
        assert reg['experiments'] or not state.get('rock_credential_received')
        end=terminal(reg,cfg)
        write(PUBLIC/'terminal_checks.json',end)
        records=e.records()
        audit=gate0(e,cfg,records)
        write(PUBLIC/'gate0_shared_val3_audit.json',audit)
        usage,events=ledger(e)
        assert audit['passed'] or not events
        assert state['model_api_calls']==usage['model_api_calls'] and state['api_tokens']==usage['api_tokens']
        receipts=grades(e,records,cfg,reg)
        write(PUBLIC/'grade_receipts.json',receipts)
        stages,manifest=checkpoints(e,records,events)
        if job['status']=='SUCCESS':
            assert len(stages)==4 and not usage['retained'] and not usage['bound_violations']
        manifest['remaining_scope_budget']=usage['remaining']
        write(PUBLIC/'resume_manifest.json',manifest)
        failure=e.item('failure') if e.has('failure.json') else []
        summary=dict(job=job,gate0_passed=audit['passed'],source_split_sha256=SPLIT,stages=stages,
            partial_stage=state['step'] if failure else None,error_type=state.get('error_type'),
            failure_frames=failure,ledger=usage,grade_checkpoints=len(receipts),
            ledger_by_round=[dict(round=i,calls=sum(x['round']==i for x in events),tokens=sum(x['used'] for x in events if x['round']==i)) for i in range(4)],
            authorizations=FLAGS,target_rounds=3,seed=42,worker_sha256=proof['sha256'],worker_members=proof['members'])
    import oss2
    assert not any('envelope' in x.key for x in oss2.ObjectIterator(store(),prefix=SCOPE))
    assert read(RUN/'cleanup.json')['remaining']==0
    write(PUBLIC/'seed42_r1_3_summary.json',summary)
    write(PUBLIC/'final_process_shutdown.json',dict(active_nebula_jobs=0,remaining_active_instances=0,
        experiments=len(end),created=len(reg['created']),remaining_encrypted_objects=0,authorizations=FLAGS))
    print('verified',len(end),len(receipts),len(stages),usage,flush=True)

if __name__=='__main__':collect()
