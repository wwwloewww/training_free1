"""Controller verification. Never execute candidate code or publish private evidence."""
from .control import *
from ..phase2c_1b_seed42_r2_3_v2.checkpoints import restore
from ..phase2c_1b_seed42_r2_3_v2.transactions import digest_tree

from ..phase2c_1b_seed42_r2_3_v2.collect import terminal,roles_evidence,verify_views,ledger,isolation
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
        assert int(slot[1:])>=32 and not late
        ack=json.loads(store().get_object(SCOPE+'grade-acks/'+slot+'.json').read())
        assert ack==dict(sha256=digest(payload),bytes=len(payload))
        write(RUN/(slot+'.json'),ack)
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

def checkpoint_key(label):
    return prior_run.round_key(label) if label=='round-2' else round_key(label)

def checkpoints(e,records,events):
    from ..phase2c_1b_seed42_r2_3_v2.checkpoints import changes
    from ..phase2c_1b_seed42_r2_3_v2.lifetimes import validate
    sys.path.insert(0,str(BUNDLE))
    import audit,isolation as rules
    assert Path(rules.__file__).resolve()==BUNDLE/'isolation.py'
    security_audit,contamination_audit=audit.security_audit,audit.contamination_audit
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
            key=checkpoint_key(label)
            if not store().object_exists(key+'.ack'):
                assert label=='round-3'
                break
            proof=json.loads(store().get_object(key+'.ack').read())
            write(p,proof)
            assert proof['label']==label
            if label=='round-2':assert proof['sha256']==R2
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
            calls=[x for x in (events if i==2 else events[1493:]) if x['round']==i]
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
            if i==2:
                assert read(f/'recovery.json')==read(prior_run.PUBLIC/'r2_recovery.json')
                segments=[validate(a,a[0]['host_pid_namespace']) for a in (roles['prior'],roles['resumed'])]
                assert segments[0]==read(prior_run.PUBLIC/'r2_recovery.json')['roles']
                assert segments[1]['roles']=={'outer_meta':1}
                assert not e.has('episodes/round-2/prior_receipts.json')
                assert r['optimizer']['recovered_from']==read(v2.PUBLIC/'delivery_archive.json')['worker_sha256']
                pid=dict(segments=segments,role_count=26,conflicts=0)
            else:pid=validate(roles,roles[0]['host_pid_namespace'])
            assert pid==read(f/'pid.json') and pid['role_count']==m['grades']+2
            with tarfile.open(fileobj=io.BytesIO(raw)) as bundle:
                for member in bundle:
                    if member.isfile() and member.name.startswith('grades/'):
                        if i==2:
                            assert member.name=='grades/prior_receipts.json'
                            assert json.load(bundle.extractfile(member))==read(v2.PUBLIC/'grade_receipts.json')
                        else:
                            assert bundle.extractfile(member).read()==e.data('episodes/'+label+'/'+member.name[7:])
                if i==3:
                    assert read(f/'replay.json')==e.item('replay')
                    assert e.item('episodes/round-3/prior_receipts')==read(prior_run.PUBLIC/'grade_receipts.json')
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
    cost=sum(r['tokens'] for r in [previous,*results])+7293310
    seconds=round(sum(r['seconds'] for r in [previous,*results])+read(v2.PUBLIC/'seed42_r2_3_summary.json')['job']['seconds']+read(prior_run.PUBLIC/'seed42_r2_3_summary.json')['job']['seconds']-results[0]['seconds'],3)
    manifest=dict(round3_available=ready,round1_sha256=ROUND1_CHECKPOINT_SHA256,continuation_authorized=False,seed=42,split_sha256=SPLIT,
        verified_labels=[x[0] for x in blobs],restore_verified=bool(blobs),recomputed_calls=0,
        checkpoints=[dict(uri=base_uri+checkpoint_key(n),sha256=h) for n,raw,h in blobs],
        baseline_sha256=QUARANTINED_BASELINE_SHA256,
        h3_sha256=results[-1]['h_sha256'] if ready else None,g3_sha256=results[-1]['g_sha256'] if ready else None,
        estimate_method='sum of R1-R3 including interrupted R3 spend and all prior job durations, excluding provider probe tokens',
        estimated_r4_r6_tokens=cost if ready else None,
        seconds_include_v2_job_and_timeout=True,estimated_r4_r6_seconds=seconds if ready else None)
    return results,manifest,cumulative

def combined_views(e):
    # Only archived executor transcripts are needed to verify training-only views.
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress((WORK/'worker.gz').read_bytes())),mode='r:') as t:
        prior=Evidence(t)
        class Views:
            extra={n for n in prior.names if n.startswith('output/e/r3-') and n.endswith('-executor/output/actor_result.json')}
            names=e.names|extra
            has=e.has
            def item(self,f):
                return (prior if 'output/'+f+'.json' in self.extra else e).item(f)
        return verify_views(Views())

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
            assert e.item('baseline_adoption')==read(v2.PUBLIC/'baseline_adoption.json')
            assert digest(e.data('baseline/'+OLD_DB))==e.item('baseline_adoption')['history_db_sha256']
        pid={f'round-{i}':roles_evidence(e,i) for i in ROUNDS_ALLOWED}
        restored=e.item('round1_restore') if e.has('round1_restore.json') else None
        if restored:
            assert restored==dict(restored=True,recomputed_calls=0,h1_sha256=H0,g1_sha256=G1,
                history_length=2,failed_traces=3,validation_score=.2,source_sha256=ROUND1_CHECKPOINT_SHA256)
        if job['status']=='SUCCESS':assert restored
        usage,events=ledger(e)
        probes=[x for x in events if x['round']==0]
        if events:
            assert events[:len(probes)]==probes and len(probes)==1
            assert len(events)>=1493 and sum(x['used'] for x in events[:1493])==29847190
            assert all(x['round']==3 for x in events[1493:])
            with tarfile.open(fileobj=io.BytesIO(gzip.decompress((WORK/'worker.gz').read_bytes())),mode='r:') as old:
                before=Evidence(old)
                assert events[:1493]==ledger(before)[1]
                assert before.item('thinking_budget_preflight')==e.item('thinking_budget_preflight')
                for name in before.names:
                    if name.startswith('output/provider/') and not name.endswith('/usage.json'):
                        assert e.data(name[7:])==before.data(name[7:])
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
        from ..phase2c_1b_seed42_r2_3_v2.loop_guard import LOOP_END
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
            assert len(receipts)==pid['round-3']['roles']['executor']
        for stage in stages:
            if stage['round']==2:
                assert pid['round-2'] is None
                graded_stage=read(v2.PUBLIC/'grade_receipts.json')
                assert len(graded_stage)==24
            else:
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
        replay=e.item('replay') if e.has('replay.json') else None
        if replay:
            assert replay['parent']==WORKER and replay['round2']==R2 and replay['cached_grade_slots']==8
            assert replay['prefix_responses']==7 and replay['prior_roles']==read(prior_run.PUBLIC/'seed42_r2_3_summary.json')['pid']['round-3']
            assert e.item('round2_restore')==dict(restored=True,source_sha256=R2,recomputed_calls=0)
            write(PUBLIC/'replay.json',replay)
        else:assert len(events)<=1493
        failure=e.item('failure') if e.has('failure.json') else []
        summary=dict(offline_recovered_slots=[r['slot'] for r in receipts if r['offline_recovered']],tool_failures=tool_failures,rock_read_retries=dict(retry_stats),round1_restore=restored,cumulative_diff=cumulative,local_loop_cap_episodes=len(loop_slots),local_loop_cap_slots=loop_slots,
            local_loop_cap_grading_verified=verified_loops,job=job,compression=combined_views(e),incomplete_slots=incomplete_slots,pid=pid,baseline_adopted=adopted,baseline_recomputed_calls=0,gate0_rerun=False,
            thinking_budget=AUTH["thinking_budget"],stage0_passed=micro['passed'],historical_tokens=HISTORICAL_CONFIRMED,cumulative_confirmed_tokens=HISTORICAL_CONFIRMED+usage['api_tokens'],source_split_sha256=SPLIT,stages=stages,
            partial_stage=state['step'] if failure else None,error_type=state.get('error_type'),
            failure_frames=failure,ledger=usage,grade_checkpoints=len(receipts),
            ledger_by_round=[dict(round=i,calls=sum(x['round']==i for x in events),tokens=sum(x['used'] for x in events if x['round']==i)) for i in ROUNDS_ALLOWED],
            authorizations=FLAGS,target_rounds=3,seed=42,worker_sha256=proof['sha256'],worker_members=proof['members'])
    summary.update(transport_stage=LOCAL.name,prior_delivery_sha256=DELIVERY,
        prior_calls=1493,reused_grades=8 if replay else 0,replayed_optimizer_responses=7 if replay else 0,stage0_recomputed=False,
        new_calls=max(0,usage['model_api_calls']-1493),new_tokens=max(0,usage['api_tokens']-29847190))
    assert not summary['offline_recovered_slots']
    import oss2
    assert not any('envelope' in x.key for x in oss2.ObjectIterator(store(),prefix=SCOPE))
    assert read(RUN/'cleanup.json')['remaining']==0
    write(PUBLIC/'seed42_r2_3_summary.json',summary)
    write(PUBLIC/'final_process_shutdown.json',dict(active_nebula_jobs=0,remaining_active_instances=0,
        experiments=len(end),created=len(reg['created']),remaining_encrypted_objects=0,authorizations=FLAGS))
    print('verified',len(end),len(receipts),len(stages),usage,flush=True)

if __name__=='__main__':collect()
