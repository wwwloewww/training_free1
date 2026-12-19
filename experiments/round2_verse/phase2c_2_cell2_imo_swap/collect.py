"""Verify closed worker evidence, without importing generated hooks or resending requests."""
from control import *
import gzip,tarfile,io,sqlite3,contextlib,tempfile,math
sys.path.insert(0,str(B))
from checkpoint import verify,resume,pack
from phase2b_rev8_resume.imo_domain import normalized_label,POINTS
from phase2b_rev8_resume.native_streaming import collect_sse
from meter import MODELS,totals
from lifetimes import validate
OUT=T/'delivery'
OSS='oss://dlporn-data-crawler/'
def fetch(key,p,h=None):
    assert (key.startswith(SCOPE) or key in (point('S0'),point('S0')+'.ack')) and '..' not in key
    p.parent.mkdir(parents=True,exist_ok=True)
    if not p.exists():
        tmp=p.with_name(p.name+'.downloading')
        subprocess.run(['/usr/local/bin/ossutil','cp',OSS+key,str(tmp),'-f','--output-dir',str(T)],env=clean_env(),check=True,stdout=subprocess.DEVNULL,timeout=900)
        tmp.replace(p)
    raw=p.read_bytes()
    assert h is None or sha(raw)==h
    return raw
def platform():
    tid=read(T/'task.json')['task_id']
    row,=json.loads(cli('task','list','--job_name',JOB,'--output','json','--silent','--nebula_project','nebula_trial'))
    assert row['task_id']==tid and row['job_name']==JOB
    status=row['status'].upper()
    if status=='SUCCESSFUL':status='SUCCESS'
    assert status in TERMINAL
    info=json.loads(cli('task','get',tid,'-e','--output','json','--nebula_project','nebula_trial'))
    cfg=info['task_submit']['submit_job_config']
    assert cfg['algo_name']=='pytorch260' and cfg['scheduler_queue']=='nebula_dev' and cfg['script']=='worker.py'
    assert cfg['max_failover_times']==0 and int(info['application']['workerNum'])==1
    assert all(cfg['worker'][k]==v for k,v in dict(cpu_cores=12,gpu_cores=0,memory_m=24576,instance_num=1).items())
    return dict(task_id=tid,status=status,seconds=row['duration'],cpu=12,gpu=0,queue='nebula_dev')
def retrieve():
    plat=platform()
    cleanup()
    write(T/'platform.json',plat)
    obs=json.loads(fetch(SCOPE+'status.json',T/'terminal.json'))
    assert obs['terminal']
    payload=fetch(SCOPE+'results.tar.gz',OUT/'worker.tar.gz',obs['artifact']['sha256'])
    assert len(payload)==obs['artifact']['bytes']
    with tarfile.open(fileobj=io.BytesIO(payload)) as t:
        index=json.load(t.extractfile('output/ARCHIVE_SHA256.json'))
        assert sorted(t.getnames())==sorted([*index,'output/ARCHIVE_SHA256.json'])
        for k,v in index.items():
            m=t.getmember(k)
            assert '..' not in Path(k).parts and k.startswith('output/')
            b=t.extractfile(m).read() if m.isfile() else m.linkname.encode()
            assert len(b)==v['bytes'] and sha(b)==v['sha256']
        print(plat,len(index))
        for n in ('failure.json','provider/failures.json','preflight.json','terminal.json'):
            if 'output/'+n in index:print(n,str(json.load(t.extractfile('output/'+n)))[:600])
        summary=json.load(t.extractfile('output/summary.json')) if 'output/summary.json' in index else dict(acks={},rows={})
        if 'output/baseline_restore.json' in index:
            log=json.loads(gzip.decompress(fetch(SCOPE+'ledger.gz',OUT/'ledger.gz')))
            print('journal',log['sequence'],log['primary'])
        for label,proof in summary['acks'].items():
            assert label in LABELS
            key=point(label)
            ack=json.loads(fetch(key+'.ack',OUT/'acks'/(label+'.json')))
            assert ack==proof
            raw=fetch(key,OUT/'checkpoints'/(label+'.tar.gz'),proof['sha256'])
            assert len(raw)==proof['bytes'] and verify(raw)==proof['members']
            with tempfile.TemporaryDirectory(dir=T) as tmp:
                dst=Path(tmp)/'r'
                record=resume(raw,dst)
                for file in dst.rglob('*'):
                    if file.is_file():
                        match='output/states/'+label+'/'+str(file.relative_to(dst))
                        assert index[match]['sha256']==sha(file.read_bytes())
                write(OUT/'acks'/(label+'.restore.json'),record)
    print('verified',len(summary['acks']),'checkpoints')
def recalc(record):
    pred=record['raw'];truth=record['expected']
    assert set(pred)==set(truth)==set(record['keys'])
    n=len(pred);correct=valid=err=0
    for k,v in pred.items():
        a=normalized_label(v);b=normalized_label(truth[k])
        correct+=a==b;valid+=a in POINTS
        err+=abs(POINTS[a]-POINTS[b]) if a in POINTS else 7
    grade=record['grade']
    assert grade['grader_llm_calls']==0 and grade['offline_grader'] and grade['n']==n
    for key,value in zip(('exact_label_accuracy','valid_label_rate','normalized_MAE'),(correct/n,valid/n,err/(7*n))):
        assert math.isclose(grade[key],value,abs_tol=1e-12)
    return {k:grade[k] for k in ('exact_label_accuracy','valid_label_rate','normalized_MAE')}
def reconcile():
    check(B);baseline()
    obs=read(T/'terminal.json');plat=read(T/'platform.json')
    assert plat['status'] in TERMINAL
    with tarfile.open(OUT/'worker.tar.gz') as t:
        def get(k):return t.extractfile('output/'+k).read()
        def obj(k):return json.loads(get(k))
        names=set(t.getnames())
        assert obj('reviewed-source-manifest.json')==read(B/'source-manifest.json')
        samples=set()
        for k in names:
            if k.endswith('/inputs/episode.json'):
                ep=json.loads(t.extractfile(k).read())
                if 'task_view' in ep:
                    view=ep['task_view']
                    assert set(view)=={'problem','solution','grading_guidelines','student_answer','output_contract'}
                    for field,v in view.items():
                        if field!='output_contract' and len(v)>24:samples.add(v[:90])
        write(T/'private_samples.json',sorted(samples))
        summary=obj('summary.json') if 'output/summary.json' in names else dict(rows=[],acks={},usage=dict(api_tokens=0,model_api_calls=0,unknown_requests=0))
        usage=summary['usage']
        events=[]
        if 'output/ledger.sqlite' in names:
            with tempfile.TemporaryDirectory(dir=T) as tmp:
                db=Path(tmp)/'db'
                db.write_bytes(get('ledger.sqlite'))
                with contextlib.closing(sqlite3.connect('file:'+str(db)+'?immutable=1',uri=True)) as conn:
                    assert conn.execute('pragma integrity_check').fetchone()==('ok',)
                    assert json.loads(conn.execute('select policy from settings').fetchone()[0])==AUTH
                    allrows=conn.execute('select * from events order by rowid').fetchall()
                    if 'output/baseline_restore.json' in names:
                        original=Path(tmp)/'baseline.db'
                        original.write_bytes(get('states/S0/ledger.sqlite'))
                        with contextlib.closing(sqlite3.connect('file:'+str(original)+'?immutable=1',uri=True)) as old:
                            assert old.execute('select * from events order by rowid').fetchall()==allrows[:102]
                        log=json.loads(gzip.decompress((OUT/'ledger.gz').read_bytes()))
                        exact=[dict(request_id=i,stage=a,role=r,model=m,reserved=b,used=u,state=s,**json.loads(t)) for i,a,r,m,b,u,s,t in allrows]
                        assert exact==log['ledger']['events'] and log['summary']==usage
                        assert all(e['stage'] in ARM for e in exact[102:])
                        assert log['sequence']>=1+2*(len(exact)-102) or plat['status']!='SUCCESS'
                    for rid,stage,role,model,bound,used,state,meta in allrows:
                        m=json.loads(meta)
                        assert role in MODELS and stage in CAPS and model==MODELS[role]
                        if stage in ('micro','S0'):
                            assert state=='settled' and used==m['usage']['total_tokens']<=bound
                            events.append(dict(stage=stage,role=role,state=state,used=used,**m))
                            continue
                        raw=get('provider/'+rid+'.json')
                        assert sha(raw)==m['wire_sha256']
                        doc=json.loads(raw)
                        assert doc['temperature']==0 and doc['enable_thinking'] and doc['model']==model
                        if role=='executor':assert doc['thinking_budget']==16384 and not doc.get('tools')
                        else:assert 'thinking_budget' not in doc
                        if state=='settled':
                            result=collect_sse(io.BytesIO(get('provider/'+rid+'.sse')))
                            assert result['model']==model and result['usage']==m['usage'] and used==m['usage']['total_tokens']<=bound
                            if stage=='micro':assert result['choices'][0]['finish_reason']=='stop'
                        events.append(dict(stage=stage,role=role,state=state,used=used,**m))
            assert len(events)==usage['model_api_calls'] and sum(e['used'] or 0 for e in events)==usage['api_tokens']
            assert totals(events)==usage['roles']
        rows=summary['rows'];acks=summary['acks']
        proofs=[]
        for label in acks:
            proofs.append(dict(read(OUT/'acks'/(label+'.restore.json')),sha256=acks[label]['sha256'],bytes=acks[label]['bytes']))
        for i,row in enumerate(rows):
            if i and LABELS[i] not in acks:raise ValueError('Uncommitted row cannot be scored')
            label=LABELS[i];stage='states/'+label+'/'
            assert row['arm']==('S0' if not i else ARM[(i-1)//3])
            records=obj(stage+'roles.json')
            assert row['isolation']==validate(records,records[0]['host_pid_namespace'])
            for k in ('train','validation'):
                evidence=obj(stage+'formal_'+k+'.json')
                assert len(evidence['keys'])==50 and recalc(evidence)==row[k]
            for j,p in enumerate(row['probes']):
                evidence=obj(stage+'probe'+str(j)+'.json')
                assert recalc(evidence)==p['metrics'] and len(evidence['keys'])==p['n']
            assert row['validated_before_submit']==any(p['tree']==row['candidate_tree'] and p['name']=='validation_aggregate' for p in row['probes'])
            if i:
                prev=rows[i-1] if row['generation']>1 else rows[0]
                accepted=row['validation']['exact_label_accuracy']>prev['retained']['exact_label_accuracy']
                assert row['admitted']==accepted and row['retained_tree']==(row['candidate_tree'] if accepted else prev['retained_tree'])
            assert totals([e for e in events if e['stage']==row['arm'] and e['generation']==row['generation']])==row['usage']
        passed=plat['status']=='SUCCESS' and obs['status']=='completed'
        if passed:
            assert len(rows)==len(acks)==10 and list(acks)==LABELS and all(e['state']=='settled' for e in events)
            assert [e['role'] for e in events if e['stage']=='micro']==list(MODELS)
            assert usage['original_budget_charged']==usage['api_tokens']+OLD_G0<=TOTAL and all(usage['substage_tokens'][k]<=v for k,v in CAPS.items())
            assert obj('terminal.json')['csv']==CSV and obj('preflight.json')['csv']==CSV
            assert obs['engine_namespace_stopped']
        print('success',passed,'tokens',usage['api_tokens'],'checkpoints',len(acks))
        return dict(passed=passed,platform=plat,usage=usage,rows=rows,checkpoints=proofs,error=obs.get('error_type'),micro=obj('provider/micro.json') if 'output/provider/micro.json' in names else [],csv_before='output/preflight.json' in names,csv_after='output/terminal.json' in names)

def report(s,reason):
    usage=s['usage'];rows=s['rows']
    status='完成' if s['passed'] else '失败止损'
    proof=s['checkpoints']
    history=read(P/'historical_integrity.json')
    history.update(after=True,csv_preverified=s['csv_before'],csv_postverified=s['csv_after'],verified_members=True)
    write(P/'historical_integrity.json',history)
    write(P/'resume_manifest.json',dict(checkpoints=proof,restored=len(proof),complete=len(proof)==10,recomputed_calls=0 if proof else None))
    write(P/'swe_bleed_audit.json',dict(method='Added lines vs retained parent and optimizer reasoning only. Non-overlapping case-insensitive UTF-8 matches. Correlation does not establish causation.',results=[dict(arm=x['arm'],round=x['generation'],**x['bleed']) for x in rows if x['generation']]))
    table=[];lines=['# Cell 2 · Seed 42 · IMO 冻结教练交换检验','',f'**{status}**。{reason}','',
      '|教练|轮次|验证准确率|合法率|归一化 MAE|采纳|保留准确率|新文本 / 推理命中字节率|Token|',
      '|---|---|---:|---:|---:|---|---:|---:|---:|']
    for i,label in enumerate(LABELS):
        arm='S₀' if not i else ARM[(i-1)//3];r=0 if not i else (i-1)%3+1
        if i>=len(rows):
            lines.append(f'|{arm}|{r}|—|—|—|—|—|—|—|')
            continue
        x=rows[i];v=x['validation'];a=v['exact_label_accuracy'];b=v['valid_label_rate'];c=v['normalized_MAE']
        y=x['retained']['exact_label_accuracy'];bleed=x['bleed']
        d=bleed['new_h']['share'];e=bleed['reasoning']['share']
        admit='是' if x['admitted'] else '否' if i else '—'
        lines.append(f"|{arm}|{r}|{a:.2%}|{b:.2%}|{c:.4f}|{admit}|{y:.2%}|{d:.2%} / {e:.2%}|{x['tokens']:,}|")
    for arm in ARM:
        group=[x for x in rows if x['arm']==arm]
        table.append(dict(arm=arm,rounds=len(group),admissions=sum(x['admitted'] for x in group),last_retained=group[-1]['retained'] if group else None,formal_round_cost=sum(x['tokens'] for x in group)))
    write(P/'arm_comparison_table.json',dict(arms=table,rounds=rows))
    lines.extend(['','表中横线表示未获得对应成绩。主判据是共享验证准确率严格提高，打平回滚。差值均为当前值减共享基线，MAE 越低越好。',''])
    if s['passed']:
        v=[x['last_retained']['exact_label_accuracy'] for x in table]
        lines.append('最终保留准确率按臂比较，G₃ 相对 G₀ 为 %+.2f 个百分点，相对通用教材为 %+.2f 个百分点。仅为单种子共享验证结果，不能证明跨任务总体效应。'%((v[1]-v[0])*100,(v[1]-v[2])*100))
        lines.append('三臂准入次数依次为 '+ '、'.join(str(x['admissions'])+'/3' for x in table)+'。')
    else:lines.append('三臂对照不完整，不推断正迁移、零效应或负迁移。未自动重跑。')
    lines.extend(['',f"星云任务 `{s['platform']['task_id']}` 使用 12 CPU、0 GPU。已核验 {len(proof)} 个云端检查点。",f"可核验账本含微探针和共享基线，共 {usage['model_api_calls']} 笔，确认 {usage['api_tokens']:,} Token，账本内未知请求 {usage['unknown_requests']} 笔。旧 G₀ 末次心跳为 104,765，缺失尾段按上界另留 6,895,235，旧作业首因未定。原总预算计入 {usage.get('original_budget_charged',OLD_G0):,} / 25,000,000 Token。未使用 ROCK 或外层模型。",'','概念命中率分母是对应新增文本或推理的 UTF-8 字节数，术语共现无法单独证明输出格式受污染。详见[逐轮证据](arm_comparison_table.json)、[检查点](resume_manifest.json)和[回读回执](delivery_archive.json)。'])
    (P/'CELL2_IMO_SWAP_REPORT.md').write_text('\n'.join(lines)+'\n')
    write(P/'cell2_imo_swap_summary.json',dict(s,reason=reason))
def prepare_delivery():
    tests('final')
    assert read(T/'tested.json')==manifest()
    shutil.copyfile(T/'old.gz',OUT/'prior_failure.tar.gz')
    for name in manifest():
        p=OUT/'submitted'/name;p.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(B/name,p)
    for name in ('intent.json','task.json','platform.json','offline.log','packaging.log','final.log','cleanup.json','terminal.json'):
        shutil.copyfile(T/name,OUT/name)
    (OUT/'reports').mkdir(exist_ok=True)
    for p in P.iterdir():
        if p.name not in ('delivery_archive.json','final_process_shutdown.json'):shutil.copyfile(p,OUT/'reports'/p.name)
    data=pack(OUT);n=verify(data)
    (T/'evidence.tar.gz').write_bytes(data)
    print('packed',n,len(data),sha(data))
def upload():
    p=T/'evidence.tar.gz';key=SCOPE+'delivery/evidence.tar.gz'
    h=sha(p.read_bytes());n=verify(p.read_bytes())
    s=store()
    if not s.object_exists(key):
        subprocess.run(['/usr/local/bin/ossutil','cp',str(p),OSS+key,'--output-dir',str(T)],env=clean_env(),input=b'n\n',check=True,timeout=1200)
    b=fetch(key,T/'readback.tar.gz',h)
    assert n==verify(b)
    receipt=dict(uri=OSS+key,bytes=len(b),sha256=h,readback_sha256=sha(b),verified_members=n+1,full_cli_readback=True,all_members_verified=True)
    write(P/'delivery_archive.json',receipt);print(receipt)

def peek(label):
    assert label in LABELS
    key=point(label)
    ack=json.loads(fetch(key+'.ack',OUT/'acks'/(label+'.json')))
    raw=fetch(key,OUT/'checkpoints'/(label+'.tar.gz'),ack['sha256'])
    assert len(raw)==ack['bytes'] and verify(raw)==ack['members']
    with tempfile.TemporaryDirectory(dir=T) as tmp:
        dst=Path(tmp)/'r'
        proof=resume(raw,dst)
        row=read(dst/'state.json')['completed'][-1]
        for k in ('train','validation'):assert recalc(read(dst/('formal_'+k+'.json')))==row[k]
        print(proof, {k:row[k] for k in ('validation','train','admitted','validated_before_submit','tokens','isolation','bleed')})

def interrupted():
    """Use the standalone committed checkpoint only. Never treat heartbeat delta as a closed ledger."""
    baseline();check(B)
    plat=read(T/'platform.json');o=read(T/'terminal.json')
    failure=read(T/'failure-proof.json')
    assert plat['status']=='FAILED' and o['step']=='G0_neutral-R1' and o['committed']==1
    assert failure['signed_headers_match'] and not failure['sent_headers_match']
    assert not o.get('terminal') and o['handoff_complete']
    raw=(OUT/'checkpoints/S0.tar.gz').read_bytes()
    ack=read(OUT/'acks/S0.json')
    assert sha(raw)==ack['sha256'] and len(raw)==ack['bytes'] and verify(raw)==ack['members']
    with tempfile.TemporaryDirectory(dir=T) as tmp:
        dst=Path(tmp)/'restored'
        proof=resume(raw,dst)
        assert proof['retained_tree']==S0
        state=read(dst/'state.json')
        assert state['seed']==42 and state['g_hashes']==read(B/'trees.json')
        row,=state['completed']
        assert row['candidate_tree']==S0==row['retained_tree']
        samples=[v[:90] for t in state['examples'] for k,v in t['task_view'].items() if k!='output_contract' and len(v)>24]
        split=read(B/'frozen-imo-split-manifest.json')['domains']['imo_grading']['splits']
        for i,k in enumerate(('train','validation')):
            items=read(dst/('formal_'+k+'.json'))
            spec=split[('train','val')[i]]
            ids={sha(('imo_grading/imo_swap_'+k+'/'+x).encode())[:24] for x in spec['ids']}
            assert len(ids)==50 and set(items['keys'])==ids and spec['sha256']==CSV[i]
            samples.extend(ids)
            assert recalc(items)==row[k] and row[k]['valid_label_rate']>=.95 and 0<row[k]['exact_label_accuracy']<1
        write(T/'private_samples.json',samples)
        records=read(dst/'roles.json')
        assert len(records)==100 and row['isolation']==validate(records,records[0]['host_pid_namespace'])
        assert all(r['container_exit_code']==0 and r['identity']['no_private_imo_mounts'] and r['identity']['private_domain_module_absent'] for r in records)
        with contextlib.closing(sqlite3.connect('file:'+str(dst/'ledger.sqlite')+'?immutable=1',uri=True)) as db:
            assert json.loads(db.execute('select policy from settings').fetchone()[0])==AUTH
            events=[]
            for stage,role,model,bound,used,status,meta in db.execute('select stage,role,model,bound,used,state,metadata from events order by rowid'):
                m=json.loads(meta)
                assert status=='settled' and 0<used==m['usage']['total_tokens']<=bound and MODELS[role]==model
                assert m['thinking_budget']==(16384 if role=='executor' else None)
                events.append(dict(stage=stage,role=role,used=used,**m))
        assert [(x['stage'],x['role']) for x in events]==[('micro','executor'),('micro','optimizer')]+[('S0','executor')]*100
        assert row['usage']==totals(events[2:]) and sum(e['used'] for e in events[2:])==row['tokens']==673588
        assert sum(e['used'] for e in events)==proof['api_tokens']==673844
        assert o['api_tokens']==778609 and o['model_api_calls']==109 and o['unknown_requests']==0
    write(OUT/'acks/S0.restore.json',proof)
    for f in ('failure-proof.json','terminal.json','cleanup.json'):shutil.copyfile(T/f,OUT/('last-heartbeat.json' if f=='terminal.json' else f))
    history=read(P/'historical_integrity.json')
    history.update(after=True,csv_preverified_by_worker_gate=True,csv_postverified=None,local_frozen_reverified=True,checkpoint_members=ack['members'],worker_terminal_received=False)
    write(P/'historical_integrity.json',history)
    write(P/'resume_manifest.json',dict(checkpoints=[dict(proof,sha256=ack['sha256'],bytes=ack['bytes'])],complete=False,restored=1,recomputed_calls=0,paid_resume_authorized=False,missing=LABELS[1:]))
    write(P/'arm_comparison_table.json',dict(baseline=row,arms=[dict(arm=a,committed_rounds=0,admissions=None,metrics=None,last_observed_tokens=o['substage_tokens'][a]) for a in ARM]))
    write(P/'swe_bleed_audit.json',dict(results=[],status='unavailable',reason='No arm checkpoint committed. No optimizer traces recovered. Missing data are not zero hits.'))
    observed={k:o[k] for k in ('step','roles','api_tokens','model_api_calls','substage_tokens','unknown_requests','stopped','heartbeat_unix')}
    summary=dict(status='failed',platform=plat,error=failure,primary_error=None,partial_only=True,verified_checkpoint_tokens=proof['api_tokens'],verified_checkpoint_calls=len(events),micro_tokens=256,micro_roles=totals(events[:2]),micro_passed_by_gate=True,baseline=row,last_heartbeat=observed,final_tokens=None,final_unknown_requests=None,automatic_relaunches=0,transfer_conclusion=None,missing=['final_ledger','full_provider_traces','G0_R1_interruption_diagnostics','all_arm_checkpoints'])
    write(P/'cell2_imo_swap_summary.json',summary)
    print('reconciled',proof)

def timeout_evidence():
    """Match complete task views privately. Different student answers can share a problem."""
    j=json.loads(gzip.decompress((OUT/'ledger.gz').read_bytes()))
    assert j['primary']['error']=='TimeoutExpired'
    events=j['ledger']['events']
    assert len(events)==586 and all(r['state']=='settled' for r in events)
    wires={}
    with tarfile.open(OUT/'worker.tar.gz','r|gz') as t:
        for m in t:
            if m.name=='output/states/G0_neutral-R3/roles.json':
                roles=json.load(t.extractfile(m))
            if m.name.startswith('output/j3/actors/0038-executor/'):
                if m.name.endswith('/actor_start.json'):start=m.mtime
                if m.name.endswith('/episode.json'):episode=json.load(t.extractfile(m))
            if m.name.startswith('output/provider/') and m.name.endswith('.json'):
                wires[Path(m.name).stem]=json.load(t.extractfile(m))
    actor,=[x for x in roles if x['run']=='actors/0038-executor']
    assert actor['status']=='failed_before_result' and actor['start_receipt']
    group=[r for r in events if r['generation']==3 and r['role']=='executor']
    hit,=[r for r in group if json.loads(wires[r['request_id']]['messages'][-1]['content'])==episode['task_view']]
    assert hit==events[-1] and all(r['reserved']==300000 for r in events[-12:])
    wait=hit['reserved_unix']-start
    latency=hit['settled_unix']-hit['reserved_unix']
    assert wait+latency>episode['wall_seconds']==600 and latency<300
    return dict(primary=j['primary'],journal_sequence=j['sequence'],ledger_matches_sqlite=True,
        actor_start_to_reservation_s=round(wait,2),reservation_to_settlement_s=round(latency,2),
        max_r3_executor_s=round(max(r['settled_unix']-r['reserved_unix'] for r in group),2),
        actor_timeout_s=600,provider_timeout_s=300,matched_request_number=586,
        final_reservation=hit['reserved'],final_headroom_before_reservation=NEW_ARM_LIMIT-sum(r['used'] for r in events[102:-1]),
        cause='Executor lifetime included waiting for serial budget admission. The request settled after the actor deadline.',
        previous_attempt_primary=None,prior_tail_usage=None,prior_upper_charge=OLD_G0,automatic_relaunches=0)
