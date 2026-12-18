"""Trusted host restoration. V2 and the new host have independent PID clocks."""
import gzip,io,tarfile,collections
from evolve import *
from cloud_ack import request,require
from checkpoints import inspect
from meter import Ledger

DELIVERY='92cee9daaccb81ad9c6759c62cc2f27ff0a2ad448748efb0d5e9287b557d5e96'
WORKER='97682c77db8e3ae5e68278f0aad12628cca8475bc2c42911d6d130ea6b7f9d68'
OUTER='a4deddba6cd232b403247049d64a1c4e6b917eec930f4169fbdead402f72db56'

def download(cfg):
    with request(cfg['prior_get']) as r:
        data=r.read(cfg['prior_size']+1)
    require(digest(data)==DELIVERY)
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(data)),mode='r:') as t:
        raw=t.extractfile('worker/results.tar.gz').read()
    require(digest(raw)==WORKER)
    return raw

def restore_segment(root,out,raw):
    require(digest(raw)==WORKER)
    report=read(root/'r2_recovery.json')
    require(report['source_sha256']==DELIVERY and report['worker_sha256']==WORKER and
            report['outer_input_sha256']==OUTER and report['admitted'] is False)
    receipts=read(root/'prior_grades.json')
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw)),mode='r:') as t:
        def data(n):return t.extractfile('output/'+n).read()
        def item(n):return json.loads(data(n+'.json'))
        roles,=[n[7:-5] for n in t.getnames() if n.startswith('output/e/r2-') and n.endswith('/roles.private.json')]
        records=item(roles)
        require(isolation_check(records,records[0]['host_pid_namespace'])==report['roles'])
        require(report['roles']['roles']=={'optimizer':1,'executor':24})
        optimizer=item(roles.rsplit('/',1)[0]+'/actors/0001-optimizer/output/actor_result')
        require(optimizer['submitted'] and optimizer['turns']==15)
        firewall=Rev9ProbeFirewall(TRAIN,VAL)
        blocks=[b for m in optimizer['messages'][1:] for b in m['content']]
        for c in blocks:
            if c.get('name') in firewall.LIMITS:
                reply,=[b for b in blocks if b.get('tool_use_id')==c['id']]
                try:firewall.accept(c['name'],c['input'])
                except PermissionError:require(reply['is_error'])
                else:require(not reply['is_error'])
        require(len(firewall.calls)==6)
        groups={'candidate_train':{},'candidate_validation':{}}
        require(len(receipts)==24)
        for i,r in enumerate(receipts):
            slot=f's{i:03d}'
            folder='episodes/round-2/'+slot+'/'
            decision=item(folder+'decision')
            case=decision['case']
            meta=data(folder+slot+'.receipt.json')
            log=data(folder+slot+'.private.log')
            require(r['slot']==slot==decision['slot'] and r['cli_verified'] and r['task_sha256']==digest(case.encode()))
            require(r['checkpoint_sha256']==digest(meta+b'\n'+log) and r['log_sha256']==digest(log))
            require(r['normal_completion']==decision['normal_completion'] and r['purpose']==decision['purpose'])
            require(r['offline_recovered']==(19<=i<=22)==('checkpoint' not in decision))
            if i>=14:
                purpose='candidate_train' if i<19 else 'candidate_validation'
                require(r['purpose']==purpose and case not in groups[purpose])
                groups[purpose][case]=r
        train,val=[[groups[p][x] for x in ids] for p,ids in zip(groups,[TRAIN,VAL])]
        current=dict(generation=2,training_aggregate=metric_rows(train),validation_aggregate=metric_rows(val))
        require(current['validation_aggregate']==report['validation'] and current['training_aggregate']==report['train'])
        results=dict(train=[r['passed'] for r in train],validation=[r['passed'] for r in val])
        for n in [DB,'thinking_budget_preflight.json']:
            with (out/n).open('xb') as file:file.write(data(n))
        prior=out/'prior-provider'
        prior.mkdir(mode=0o700)
        for n in t.getnames():
            if n.startswith('output/provider/') and n!='output/provider/usage.json':
                require(Path(n).suffix in ('.json','.sse') and Path(n).parent.as_posix()=='output/provider')
                with (prior/Path(n).name).open('xb') as f:f.write(t.extractfile(n).read())
        require(len(list(prior.iterdir()))==2260)
        db=Ledger(out/DB,restore=True)
        summary=db.summary()
        require(summary==item('ledger_summary') and summary['model_api_calls']==1130 and
                summary['remaining']==32674916 and summary['roles']['outer_meta']['calls']==0)
        require(db.db.execute('pragma integrity_check').fetchone()==('ok',))
        return db,dict(records=records,current=current,results=results,firewall=firewall,report=report)

class ContinuedRun(Run):
    def inner(self,h,g,train,validation,number,*,timeout):
        if number==3:
            return super().inner(h,g,train,validation,number,timeout=timeout)
        require(number==2 and timeout==14400 and list(train)==TRAIN and list(validation)==VAL)
        require(digest_tree(h)==H0 and digest_tree(g)==G1 and self.c.serial==24)
        self.open(h,g,number)
        self.before=dict(model_api_calls=1,api_tokens=133)
        self.co.firewall=self.c.segment['firewall']
        self.pending_h=h
        # Run.outer materializes the retained h after the strict admission decision.
        require(digest_tree(self.co.proposal)==H0)
        shutil.rmtree(self.co.proposal)
        calls=self.co.firewall.calls
        counts={k:sum(r['name']==k for r in calls) for k in Rev9ProbeFirewall.LIMITS}
        return dict(submitted=True,turns=15,probes=sorted(k for k,v in counts.items() if v),
                    probe_counts=counts,recovered_from=WORKER)

    def validate(self,h,validation,*,timeout):
        if self.number==3:return super().validate(h,validation,timeout=timeout)
        require(list(validation)==VAL and timeout==10800 and self.number==2)
        self.current=self.c.segment['current']
        self.results=self.c.segment['results']
        self.history.append(self.current)
        score=self.current['validation_aggregate']['pass_at_1']
        require(score==.2 and self.c.db.summary()['model_api_calls']==1130)
        return score

    def outer(self,g,number,score,*,timeout):
        if number==3:return super().outer(g,number,score,timeout=timeout)
        require(number==self.number==2 and timeout==3600 and score==.2)
        co=self.co
        shutil.copytree(self.pending_h,co.proposal,symlinks=True)
        require(digest_tree(co.proposal)==H0 and digest_tree(co.g)==G1)
        prompt=json.dumps(dict(round=2,aggregate_history=self.history,current_validation=score,
              probe_calls=co.firewall.calls,training_failures=self.source.initial_evidence(co.firewall,self.traces,'outer_meta')),ensure_ascii=False)
        require(digest(prompt.encode())==OUTER and self.c.db.summary()['model_api_calls']==1130)
        self.progress(step='round-2_outer',recovered_calls=1130)
        result=co._actor('outer_meta',dict(arm=co.arm,self_edit=True,wall_seconds=timeout,
            system_prompt=self.common+self.prompts['outer_interface'],tools=tools_for('outer_meta'),user_prompt=prompt))
        require(co.outer_finished and not co.active_runs)
        transfer_candidate(co.g,g)
        return dict(turns=result['turns'],finished=True)

    def precommit(self,path,record):
        if self.number==3:return super().precommit(path,record)
        self.c.broker.check()
        co=self.co
        require(not co.active_runs and not co.runtime.active and not self.source.error and not self.source.events)
        require(len(co.records)==1 and co.records[0]['role']=='outer_meta' and not record['admitted'])
        prior=self.c.segment['records']
        segments=[isolation_check(rows,rows[0]['host_pid_namespace']) for rows in (prior,co.records)]
        write(path/'pid.json',dict(segments=segments,role_count=26,conflicts=0))
        write(path/'roles.private.json',dict(prior=prior,resumed=co.records))
        write(path/'recovery.json',self.c.segment['report'])
        write(self.folder/'prior_receipts.json',read(self.c.root/'prior_grades.json'))
        self.close()
        self.c.db.snapshot(path/DB)
        after=self.c.db.summary()
        require(after['roles']['outer_meta']['calls']>0 and self.c.serial==24)
        write(path/'metrics.json',dict(round=2,train_passed=sum(self.results['train']),
            validation_passed=sum(self.results['validation']),calls=after['model_api_calls']-1,
            tokens=after['api_tokens']-133,total=after,seconds=round(time.monotonic()-self.started,3),
            seconds_scope='resumed_outer_only',grades=24,**changes(self.prev_g,path/'g',path/'g_2.diff')))
        write(path/'private_resume.json',dict(history=self.history,traces=self.traces,serial=24,
              results=self.results,role_count=26,split_sha256=SPLIT))

def start(root,out,cfg,progress):
    verify(read(root/'authorization.json'))
    assert cfg['swe_cases']==TRAIN+VAL and set(cfg['rounds'])==set(LABELS)
    plan=read(root/'swe_source_plan.json')
    assert set(plan['cases'])==set(cfg['images'])==set(TRAIN+VAL)
    assert all(digest((root/f).read_bytes())==h for f,h in read(root/'frozen_hashes.json').items())
    assert cfg['hard_token_budget']==LIMIT and cfg['operation']==NAME
    db,segment=restore_segment(root,out,download(cfg))
    progress(step='recovered_ledger',**db.summary())
    ctx=runtime=None
    try:
        from phase2b_rev8_resume.codec import encode,ALIASES
        from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
        for role in MODELS:
            encode(role,ALIASES[role],dict(messages=[dict(role='user',content='schema')],tools=_EXECUTOR_TOOLS if role=='executor' else tools_for(role),max_tokens=4096))
        keys=receive(cfg,progress)
        progress(step='reuse_preflight')
        broker=Broker(db,cfg['base_url'],keys.pop('bailian'),out/'provider',lambda:False)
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
        require(ctx.calls_before_restore==1130)
        ctx.segment,ctx.serial=segment,24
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
