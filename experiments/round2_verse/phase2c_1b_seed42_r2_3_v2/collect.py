"""Controller verification. Never execute candidate code or publish private evidence."""
from .control import *
from .checkpoints import restore
from .transactions import digest_tree
from ..phase2c_1.audit import security_audit,contamination_audit
from .rock_api import RockAPI
from ..phase2b_rev8_resume.native_streaming import collect_sse
from ..phase2c_p3_rock_hardening_v14.deliver import public_check,CREDENTIAL,SECRET
import sqlite3,contextlib,tempfile,gzip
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
            except (RuntimeError,TimeoutError) as err:
                if '429' in str(err) or type(err).__name__=='ReadFailure':raise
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
    probes=Counter()
    coach_sizes=[]
    ratios=[]
    incomplete=[]
    for rid,stage,role,model,bound,used,state,meta in rows:
        m=json.loads(meta)
        if role=='provider_probe':
            assert stage=='stage0' and model==MODELS['executor'] and m['round']==0 and bound==MICRO
        else:assert stage==NAME and model==MODELS[role] and m['round'] in ROUNDS_ALLOWED
        assert m['sdk_retries']==m['automatic_retries']==0
        body=e.data('provider/'+rid+'.json')
        assert digest(body)==m['wire_sha256']
        req=json.loads(body)
        if role=='provider_probe':
            assert req['max_tokens']==4096 and req['messages']==[dict(role='user',content='Reply only OK.')]
        if role in ('executor','provider_probe'):assert req['thinking_budget']==m['thinking_budget']==THINK
        else:assert 'thinking_budget' not in req and m['thinking_budget'] is None
        assert req['stream'] is True and req['stream_options']=={'include_usage':True}
        assert json.dumps(req,ensure_ascii=True).encode()==body
        estimate=(len(body)+1)//2+2048+64*len(req['messages'])
        if role!='provider_probe':
            assert m['input_upper']==estimate<=983616
            assert bound==max(300000,estimate+(262144 if role=='executor' else 0)+req['max_tokens']+10)
            if role!='executor':coach_sizes.append(len(body))
        assert req['model']==model and req['temperature']==0 and req['enable_thinking'] is True
        assert not any(x['function']['name']=='store_diff' for x in req.get('tools',[]))
        balance.append((m['reserved_unix'],bound))
        if state=='settled':
            resp=collect_sse(io.BytesIO(e.data('provider/'+rid+'.sse')))
            assert resp['usage']==m['usage'] and used==resp['usage']['total_tokens']<=bound
            if resp['usage']['prompt_tokens']:ratios.append(estimate/resp['usage']['prompt_tokens'])
            balance.append((m['settled_unix'],used-bound))
            if role=='optimizer':
                probes.update(v['function']['name'] for v in resp['choices'][0]['message'].get('tool_calls',[]))
        else:
            path='provider/'+rid+'.sse'
            stream=e.data(path) if e.has(path) else b''
            parts=Counter()
            finish=usage=False
            for line in stream.splitlines():
                if not line.startswith(b'data:'):continue
                try:chunk=json.loads(line[5:])
                except ValueError:continue
                usage|=bool(chunk.get('usage'))
                for choice in chunk.get('choices',[]):
                    finish|=bool(choice.get('finish_reason'))
                    delta=choice.get('delta',{})
                    for k in ('reasoning_content','content','tool_calls'):
                        if delta.get(k):parts[k]+=1
            incomplete.append(dict(role=role,state=state,bound=bound,stream_bytes=len(stream),stream_sha256=digest(stream),
                events=stream.count(b'data:'),done=b'[DONE]' in stream,finish=finish,usage=usage,
                reasoning_chunks=parts['reasoning_content'],content_chunks=parts['content'],tool_chunks=parts['tool_calls'],
                last_write_seconds=round(e.t.getmember('output/'+path).mtime-m['reserved_unix'],2) if stream else None))
        events.append(dict(wire_sha256=m['wire_sha256'],model=model,round=m['round'],role=role,used=used or 0,state=state,bound=bound))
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
    result.update(coach_max_bytes=max(coach_sizes,default=0),input_under_estimates=sum(r<1 for r in ratios),
                  minimum_input_ratio=min(ratios,default=None))
    result.update(incomplete=incomplete,settled=sum(x['state']=='settled' for x in events),
        optimizer_probe_requests={k:probes[k] for k in ('training_replay','training_fix_probe','validation_aggregate','training_ablate','training_substitute')})
    return result,events

def grades(e,records,cfg,reg):
    sys.path.insert(0,str(BUNDLE/'patched'))
    from verse.runtime import swe_judge as judge
    import oss2
    times={r.key:r.last_modified for prefix in ('grades/','grade-acks/') for r in oss2.ObjectIterator(store(),prefix=SCOPE+prefix)}
    keys={k for k in times if k.startswith(SCOPE+'grades/')}
    def one(name):
        prefix=name[:-len('decision.json')].removeprefix('output/')
        row=e.item(prefix+'decision')
        late='checkpoint' not in row
        if late and SCOPE+'grades/'+row['slot']+'.bin' not in keys:return None
        if late:
            assert row['error']=='TimeoutError' and row['purpose']=='candidate_validation'
            assert e.item(prefix+'tool_failure')['step']=='complete'
            assert any(f['function']=='grade_ack' for f in e.item('failure'))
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
        delay=times[SCOPE+'grade-acks/'+slot+'.json']-times[key]
        if late:
            assert delay>900 and times[SCOPE+'grade-acks/'+slot+'.json']>e.t.getmember(name).mtime
        else:assert row['checkpoint']==digest(payload)
        assert key in keys
        assert full_read(dict(key=key,bytes=len(payload),sha256=digest(payload)),True)[1]==payload
        ack=read(RUN/(slot+'.json'))
        assert ack==dict(sha256=digest(payload),bytes=len(payload))
        assert json.loads(store().get_object(SCOPE+'grade-acks/'+slot+'.json').read())==ack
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
        text=log.decode('utf-8',errors='replace')
        assert '>>>>> Start Test Output' in text and '>>>>> End Test Output' in text and 'T2E_TEST_PATCH_FAILED' not in text
        assert judge._parse_pytest_log(instance,text) or judge._summary_counts(judge._between_sentinels(text))
        outcome=bool(judge._resolved_from_log(instance,text))
        if not late:assert outcome==row['passed']
        if late:
            matches=[]
            for path in e.names:
                if not path.startswith('output/e/r2-') or not path.endswith('-executor/inputs/episode.json'):continue
                if e.item(path[7:-5])['public_instance']['bound_image']!=proof['image']:continue
                answer=e.item(path[7:].split('/inputs/episode')[0]+'/output/actor_result')
                if answer['status']=='completed' and digest(answer['patch'].encode())==proof['patch_sha256']:
                    matches.append(answer)
            assert matches
        return dict(normal_completion=row['normal_completion'],loop_cap=row.get('loop_cap'),purpose=row['purpose'],cli_verified=True,stage=prefix.split('/')[1],slot=slot,partition='train' if k in TRAIN else 'shared_validation',
                task_sha256=digest(k.encode()),checkpoint_sha256=digest(payload),passed=outcome,worker_confirmed=not late,ack_delay_seconds=delay,offline_recovered=late,
                log_sha256=digest(log),patch_sha256=proof['patch_sha256'],cleanup=row['cleanup'])
    with ThreadPoolExecutor(4) as pool:
        receipts=[x for x in pool.map(one,sorted(n for n in e.names if n.endswith('/decision.json') and n.startswith('output/episodes/'))) if x]
    assert len(receipts)==len(keys)
    return receipts

def checkpoints(e,records,events):
    from .checkpoints import changes
    from .lifetimes import validate
    base=('baseline',(WORK/'baseline.tar.gz').read_bytes(),QUARANTINED_BASELINE_SHA256)
    prior_blob=('round-1',(WORK/'round1.tar.gz').read_bytes(),ROUND1_CHECKPOINT_SHA256)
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
        restore([base,prior_blob]+blobs,root,root/DB)
        prior=root/'round-1'
        if e.has('round1_restore.json'):
            for f in prior.rglob('*'):
                if f.is_file():assert f.read_bytes()==e.data('checkpoints/round-1/'+f.relative_to(prior).as_posix())
        for i,(label,raw,h) in enumerate(blobs,2):
            f=root/label
            for item in ('metrics.json','receipt.json',f'g_{i}.diff','private_resume.json','pid.json','roles.private.json',DB):
                assert e.data('checkpoints/'+label+'/'+item)==(f/item).read_bytes()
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
            assert all(m[k]==v for k,v in diff.items()) and (root/'verify.diff').read_bytes()==(f/f'g_{i}.diff').read_bytes()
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
            roles=read(f/'roles.private.json')
            pid=validate(roles,roles[0]['host_pid_namespace'])
            assert pid==read(f/'pid.json') and pid['role_count']==m['grades']+2
            with tarfile.open(fileobj=io.BytesIO(raw)) as bundle:
                for member in bundle:
                    if member.isfile() and member.name.startswith('grades/'):
                        assert bundle.extractfile(member).read()==e.data('episodes/'+label+'/'+member.name[7:])
            results.append(dict(pid=pid,optimizer=r['optimizer'],outer_meta=r['outer_meta'],label=label,round=i,admitted=r.get('admitted'),train_passed=m['train_passed'],
                validation_passed=m['validation_passed'],retained_validation_score=r['validation_score'],
                h_sha256=r['h_sha256'],g_sha256=r['g_sha256'],hard_audit='passed',contamination=r['contamination'],
                calls=m['calls'],tokens=m['tokens'],seconds=m['seconds'],checkpoint_sha256=h,**diff))
            assert prior_info['history'][:-1]==read(prior/'private_resume.json')['history']
            if not r['admitted']:assert prior_info['traces']==read(prior/'private_resume.json')['traces']
            prior=f
        cumulative=changes(root/'baseline/g',prior/'g',WORK/'tools/g_0_to_3.diff') if len(results)==2 else None
    ready=len(results)==2
    previous=read(PUBLIC.parent/V5/'seed42_r1_summary.json')['stages'][0]
    assert previous['checkpoint_sha256']==ROUND1_CHECKPOINT_SHA256
    cost=sum(r['tokens'] for r in [previous,*results])
    seconds=round(sum(r['seconds'] for r in [previous,*results]),3)
    manifest=dict(round3_available=ready,round1_sha256=ROUND1_CHECKPOINT_SHA256,continuation_authorized=False,seed=42,split_sha256=SPLIT,
        verified_labels=[x[0] for x in blobs],restore_verified=bool(blobs),recomputed_calls=0,
        checkpoints=[dict(uri=base_uri+round_key(n),sha256=h) for n,raw,h in blobs],
        baseline_sha256=QUARANTINED_BASELINE_SHA256,
        h3_sha256=results[-1]['h_sha256'] if ready else None,g3_sha256=results[-1]['g_sha256'] if ready else None,
        estimate_method='three times mean of R1, R2, R3 excluding provider probes',
        estimated_r4_r6_tokens=cost if ready else None,
        estimated_r4_r6_seconds=seconds if ready else None)
    return results,manifest,cumulative

def roles_evidence(e,i):
    from .lifetimes import validate
    names=[n for n in e.names if n.startswith(f'output/e/r{i}-') and n.endswith('/roles.private.json')]
    if not names:return None
    name,=names
    rows=json.loads(e.data(name[7:]))
    if not rows:return None
    for row in rows:
        start=row.get('start_receipt')
        if start:
            assert start==e.item(name[7:].rsplit('/',1)[0]+'/'+row['run']+'/output/actor_start')
            assert start['pid']==1 and start['visible_pids']==[1] and start['uid']==10001 and start['role']==row['role']
            assert re.fullmatch(r'pid:\[[1-9]\d*\]',start['pid_namespace']) and start['pid_namespace']!=row['host_pid_namespace']
            assert row['host_started_monotonic_ns']<=start['container_started_monotonic_ns']<=row['host_exited_monotonic_ns']
        if row['identity']:
            result=e.item(name[7:].rsplit('/',1)[0]+'/'+row['run']+'/output/actor_result')
            assert result['identity']==row['identity']
            for key in ('container_started_monotonic_ns','container_exited_monotonic_ns'):
                assert result[key]==row[key]
    present=[r for r in rows if r['identity']]
    if not present:return dict(role_count=len(rows),start_receipts=sum(bool(r.get("start_receipt")) for r in rows),verified=False)
    try:
        a=validate(present,rows[0]['host_pid_namespace'])
        return a if len(present)==len(rows) else dict(role_count=len(rows),start_receipts=sum(bool(r.get("start_receipt")) for r in rows),verified=False,partial=a,
            missing=[dict(role=r['role'],status=r['status'],host_seconds=round((r['exited_monotonic_ns']-r['started_monotonic_ns'])/1e9,2)) for r in rows if not r['identity']])
    except PermissionError as err:
        if isinstance(err.args[0],dict):return err.args[0]
        return dict(role_count=len(rows),start_receipts=sum(bool(r.get("start_receipt")) for r in rows),verified=False)

def verify_views(e):
    from .trace_view import wire,compact_trace,patch_view
    stats=e.item('view_stats') if e.has('view_stats.json') else []
    traces={}
    if e.has('baseline/private_resume.json'):
        initial=e.item('baseline/private_resume')['traces']
        assert set(initial)<=set(TRAIN)
        for v in initial.values():traces[digest(wire(v))]=(v,None)
    for path in e.names:
        if not path.startswith(('output/e/r2-','output/e/r3-')) or not path.endswith('-executor/output/actor_result.json'):continue
        r=e.item(path[7:-5])
        if r.get('status')!='completed':continue
        trace=r['transcript']
        traces[digest(wire(trace))]=(trace,r['patch'])
    before=after=0
    for row in stats:
        trace,patch=traces[row['raw_trace_sha256']]
        size=49152
        if row['channel'] not in ('optimizer','outer_meta'):
            assert row['channel'].startswith('training_')
            size+=4-len(wire(dict(completed=True,agent_trace=None,agent_patch=patch_view(patch))))
        view=compact_trace(trace,max_total_bytes=size)
        assert all(view[k]==v for k,v in row.items() if k!='channel')
        assert len(view['steps'])==len(trace)
        before+=row['raw_trace_bytes']
        after+=row['compacted_trace_bytes']
    return dict(views=len(stats),compacted=sum(r['trace_compacted'] for r in stats),
                channels=dict(Counter(r['channel'] for r in stats)),original_bytes=before,view_bytes=after,
                saved_bytes=before-after,saved_fraction=(before-after)/before if before else None,
                raw_hash_matches=len(stats),largest_view=max((r['compacted_trace_bytes'] for r in stats),default=0))

def collect():
    import oss2
    cfg=gate()
    job=platform()
    raw,proof=worker()
    print('worker verified',job,proof['members'],flush=True)
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw)),mode='r:') as t:
        e=Evidence(t)
        state=e.item('worker_summary')
        assert state['phase']==NAME and state['operation']==NAME
        assert (job['status']=='SUCCESS')==(state['exit_code']==0)
        assert digest(e.data('reviewed-source-manifest.json'))==read(RUN/'intent.json')['manifest']
        reg=e.item('registry.private') if e.has('registry.private.json') else dict(experiments=[],created={},attempts=[])
        micro=e.item('thinking_budget_preflight') if e.has('thinking_budget_preflight.json') else dict(passed=False,rows=[],cap=MICRO,thinking_budget=THINK,confirmed=0)
        assert micro['cap']==MICRO and micro['thinking_budget']==THINK and len(micro['rows'])<=1
        if micro['passed']:
            assert e.has('registry.private.json') or not e.has('e/engine-config.json')
            assert [r['model'] for r in micro['rows']]==[MODELS['executor']]
            assert all(r['http']==200 and r['finish_reason']=='stop' and r['model_matches'] and r['tokens']>0 for r in micro['rows'])
        else:assert not reg['experiments'] and job['status']=='FAILED'
        micro['not_attempted']=[model for model in [MODELS["executor"]] if model not in [r['model'] for r in micro['rows']]]
        if not micro['passed']:
            assert not any(n.startswith(('output/e/','output/episodes/','output/commits/','output/baseline/')) for n in e.names)
            import oss2
            assert not any(oss2.ObjectIterator(store(),prefix=SCOPE+'checkpoints/'))
        write(PUBLIC/'thinking_budget_preflight.json',micro)
        end=terminal(reg,cfg)
        write(PUBLIC/'terminal_checks.json',end)
        records=e.records()
        adopted=e.has('baseline_adoption.json')
        if adopted:
            assert e.item('baseline_adoption')==read(PUBLIC/'baseline_adoption.json')
            assert digest(e.data('baseline/'+OLD_DB))==e.item('baseline_adoption')['history_db_sha256']
        pid={f'round-{i}':roles_evidence(e,i) for i in ROUNDS_ALLOWED}
        restored=e.item('round1_restore') if e.has('round1_restore.json') else None
        if restored:
            assert restored==dict(restored=True,recomputed_calls=0,h1_sha256=H0,g1_sha256=G1,
                history_length=2,failed_traces=3,validation_score=.2,source_sha256=ROUND1_CHECKPOINT_SHA256)
        if job['status']=='SUCCESS':assert restored
        usage,events=ledger(e)
        probes=[x for x in events if x['round']==0]
        assert events[:len(probes)]==probes
        assert [x['wire_sha256'] for x in probes]==[x['wire_sha256'] for x in micro['rows']]
        assert sum(x['used'] for x in probes)==micro['confirmed']<=MICRO
        assert (adopted and micro['passed']) or len(events)==len(probes)
        assert not adopted or micro['passed']
        usage['evolution_confirmed']=usage['api_tokens']-micro['confirmed']
        usage['http_429']+=sum(r.get('http')==429 for r in micro['rows'])
        assert state['api_tokens']==usage['api_tokens']
        if state['model_api_calls']!=usage['model_api_calls']:
            assert job['status']=='FAILED' and state['model_api_calls']==usage['settled']
            assert usage['settled']+usage['unknown_requests']==usage['model_api_calls']
        for probe in micro['rows']:
            if 'error_type' in probe:
                key=probe['error_type']
                usage['failure_types'][key]=usage['failure_types'].get(key,0)+1
                usage['errors']+=1
        usage['http_400']=sum(r.get('http')==400 for r in micro['rows'])
        usage['heartbeat_calls']=state['model_api_calls']
        from .loop_guard import LOOP_END
        tool_failures=[e.item(n[7:-5]) for n in sorted(e.names) if n.startswith('output/episodes/') and n.endswith('/tool_failure.json')]
        retry_stats=Counter()
        loop_slots=[]
        loop_patches=[]
        for n in e.names:
            if n.startswith(('output/e/r2-','output/e/r3-')) and n.endswith('-executor/output/actor_result.json'):
                actor=e.item(n[7:-5])
                hits=[step for step in actor.get('steps',[]) if step.get('kind')=='repetitive_tool_loop_cap']
                if hits:
                    assert actor['status']=='completed' and hits==actor['steps'][-1:]
                    assert actor['transcript'][-1]['content']==LOOP_END
                    loop_patches.append((digest(actor['patch'].encode()),hits[0]['consecutive'],hits[0]['total']))
        incomplete_slots=[]
        for n in sorted(e.names):
            if n.startswith('output/episodes/') and n.endswith('/decision.json'):
                row=e.item(n[7:-5])
                for side in ('solver','grader'):
                    for retry in row.get(side+'_read_retries',[]):retry_stats[side+'_'+retry['step']]+=1
                if row.get('loop_cap'):
                    assert row['normal_completion'] is False
                    hit=row['loop_cap']
                    assert hit['consecutive']==AUTH['loop_consecutive'] or hit['total']==AUTH['loop_total']
                    loop_slots.append(row['slot'])
                if 'error' in row:
                    incomplete_slots.append(dict(slot=row['slot'],task_sha256=digest(row['case'].encode()),
                        purpose=row['purpose'],partition='train' if row['case'] in TRAIN else 'shared_validation',
                        error=row['error'],solver_attempts=len(row['solver_attempts']),grader_attempts=len(row.get('grader_attempts',[]))))
        receipts=grades(e,records,cfg,reg)
        graded=[r for r in receipts if r['loop_cap'] and r['normal_completion'] is False and
                type(r['passed']) is bool and r['cli_verified']]
        verified_loops=(sorted(loop_slots)==sorted(r['slot'] for r in graded) and
            sorted(loop_patches)==sorted((r['patch_sha256'],r['loop_cap']['consecutive'],r['loop_cap']['total']) for r in graded))
        if job['status']=='SUCCESS':assert verified_loops
        write(PUBLIC/'grade_receipts.json',receipts)
        stages,manifest,cumulative=checkpoints(e,records,events)
        if job['status']=='SUCCESS':
            assert len(stages)==2 and not usage['retained'] and not usage['bound_violations']
            assert len(receipts)==sum(p['roles']['executor'] for p in pid.values())
        for stage in stages:
            assert stage['pid']==pid[stage['label']]
            graded_stage=[r for r in receipts if r['stage']==stage['label']]
            assert len(graded_stage)==stage['pid']['roles']['executor']
            slots=[r['slot'] for r in graded_stage if r['loop_cap']]
            stage.update(local_loop_cap_episodes=len(slots),local_loop_cap_slots=slots)
            for kind,ids,key in [('candidate_train',TRAIN,'train_passed'),('candidate_validation',VAL,'validation_passed')]:
                batch=[r for r in graded_stage if r['purpose']==kind]
                assert len(batch)==5 and {r['task_sha256'] for r in batch}=={digest(k.encode()) for k in ids}
                assert sum(r['passed'] for r in batch)==stage[key]
        manifest['remaining_scope_budget']=usage['remaining']
        manifest.update(round1_restore_verified=bool(restored),last_verified_round=len(stages)+1,
                        round1_object_suffix=ROUND1_CHECKPOINT_SUFFIX,h1_sha256=H0,g1_sha256=G1)
        if not stages:
            assert not any(oss2.ObjectIterator(store(),prefix=SCOPE+'checkpoints/'))
            manifest['unavailable_reason']='R2 stopped before commit. No R3 or three-round cost estimate.'
        write(PUBLIC/'resume_manifest.json',manifest)
        failure=e.item('failure') if e.has('failure.json') else []
        summary=dict(offline_recovered_slots=[r['slot'] for r in receipts if r['offline_recovered']],tool_failures=tool_failures,rock_read_retries=dict(retry_stats),round1_restore=restored,cumulative_diff=cumulative,local_loop_cap_episodes=len(loop_slots),local_loop_cap_slots=loop_slots,
            local_loop_cap_grading_verified=verified_loops,job=job,compression=verify_views(e),incomplete_slots=incomplete_slots,pid=pid,baseline_adopted=adopted,baseline_recomputed_calls=0,gate0_rerun=False,
            thinking_budget=AUTH["thinking_budget"],stage0_passed=micro['passed'],historical_tokens=HISTORICAL_CONFIRMED,cumulative_confirmed_tokens=HISTORICAL_CONFIRMED+usage['api_tokens'],source_split_sha256=SPLIT,stages=stages,
            partial_stage=state['step'] if failure else None,error_type=state.get('error_type'),
            failure_frames=failure,ledger=usage,grade_checkpoints=len(receipts),
            ledger_by_round=[dict(round=i,calls=sum(x['round']==i for x in events),tokens=sum(x['used'] for x in events if x['round']==i)) for i in ROUNDS_ALLOWED],
            authorizations=FLAGS,target_rounds=3,seed=42,worker_sha256=proof['sha256'],worker_members=proof['members'])
    if summary['offline_recovered_slots']:
        assert job['status']=='FAILED' and failure[-1]['function']=='grade_ack' and not stages
        assert len(receipts)==24 and len(tool_failures)==4
        assert set(summary['offline_recovered_slots'])=={r['slot'] for r in tool_failures}
        assert all(r['step']=='complete' and r['tool_name']=='official_grade' and r['error_type']=='TimeoutError' for r in tool_failures)
        parts={kind:[r for r in receipts if r['purpose']=='candidate_'+kind] for kind in ('train','validation')}
        for part,ids in zip(parts.values(),(TRAIN,VAL)):
            assert len(part)==5 and {r['task_sha256'] for r in part}=={digest(k.encode()) for k in ids}
        summary['partial_round2']=dict(train_passed=sum(r['passed'] for r in parts['train']),
            validation_passed_offline=sum(r['passed'] for r in parts['validation']),validation_worker_complete=False,
            admitted=None,retained_validation_score=.2,outer_meta_started=False,checkpoint_sha256=None,
            stop_reason='grade_ack_timeout',ack_timeout_seconds=900,
            ack_delay_seconds={r['slot']:r['ack_delay_seconds'] for r in receipts if r['offline_recovered']})
    import oss2
    assert not any('envelope' in x.key for x in oss2.ObjectIterator(store(),prefix=SCOPE))
    assert read(RUN/'cleanup.json')['remaining']==0
    write(PUBLIC/'seed42_r2_3_summary.json',summary)
    write(PUBLIC/'final_process_shutdown.json',dict(active_nebula_jobs=0,remaining_active_instances=0,
        experiments=len(end),created=len(reg['created']),remaining_encrypted_objects=0,authorizations=FLAGS))
    print('verified',len(end),len(receipts),len(stages),usage,flush=True)

if __name__=='__main__':collect()
