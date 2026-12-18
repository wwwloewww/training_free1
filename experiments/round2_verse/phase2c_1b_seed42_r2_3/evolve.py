"""Paid orchestration limited to the audited ten source cases."""
import subprocess,sys,time,shutil,threading,traceback,contextlib
from contract import *
from transactions import run_seed,stage_role_trees,transfer_candidate,digest_tree
from checkpoints import inspect,LABELS,changes,commit
from backend import Context,API,Source,cleared,metric_rows
from meter import Broker,Ledger,BudgetStop
from envelopes import receive
from isolation import tree_manifest,fresh_s0
from audit import security_audit,contamination_audit
from phase2b_rev8_resume.rev12_coordinator import Coordinator,audit_harness,tools_for
from phase2b_rev8_resume.rev12_domains import workspace
from lifetimes import validate as isolation_check
from adoption import adopt
import urllib.request
from rock_api import NoRedirect
from phase2b_rev8_resume.rev9_probes import Rev9ProbeFirewall
from phase2b_rev8_resume.task_cache import restore_records
from phase2b_rev8_resume.prompts import COMMON_SHA

class Run:
    def __init__(self,ctx,progress):
        self.c,self.progress=ctx,progress
        self.stage=ctx.out/'e'
        self.routes,self.g0,_=workspace(ctx.root,self.stage)
        self.h0=self.stage/'clean-h0'
        fresh_s0(self.routes['swe'][0],self.h0,self.routes['swe'][1])
        assert digest_tree(self.h0)==H0 and digest_tree(self.g0)==G0
        self.h0,self.g0=ctx.base/'h',ctx.base/'g'
        self.prev_g=ctx.out/'checkpoints/round-1/g'
        self.history=ctx.resumed['history']
        self.traces=ctx.resumed['traces']
        self.co=None
        self.checkpoints=ctx.out/'checkpoints'
        self.prompts=read(ctx.root/'phase2b_rev8_resume/micro_prompt_contracts.json')
        self.common=(ctx.root/'neutral_optimizer_contract.txt').read_text()
        assert digest(self.common.encode())==COMMON_SHA
        self.val_ids=VAL+[ctx.records[k]['instance_id'] for k in VAL]
        self.train_ids=TRAIN+[ctx.records[k]['instance_id'] for k in TRAIN]
        self.banned=[r[k] for r in ctx.records.values() for k in ('patch','test_patch') if r.get(k)]
        self.confirmed=[]
    def hard(self,path):
        issues=security_audit(path,validation_ids=self.val_ids,banned_answers=self.banned)
        if issues:write(self.c.out/'hard_failure.json',issues)
        return issues
    def soft(self,path):return contamination_audit(path,training_ids=self.train_ids)
    def open(self,h,g,n):
        c=self.c
        assert n in ROUNDS_ALLOWED and n==len(self.confirmed)+2
        assert digest_tree(g)==digest_tree(self.prev_g)
        if n==3 and c.db.summary()['remaining']<R3_RESERVE:
            self.progress(step='round3_reserve_stop')
            raise BudgetStop('Round 3 safety reserve')
        self.number=c.broker.round=n
        self.label=LABELS[n-2]
        self.started=time.monotonic()
        self.before=c.db.summary()
        self.progress(step=self.label,active_round=n,**self.before)
        assert not self.hard(g) and not audit_harness(h)
        self.project=p=stage_role_trees(self.stage,n,h,g)
        shutil.copyfile(c.root/'engine-config.json',p/'engine-config.json')
        self.folder=c.out/'episodes'/self.label
        self.source=b=Source(c,p,self.folder)
        self.co=co=Coordinator(p,c.broker,*self.routes['swe'],p/'g',tree_manifest(p/'g'),b,
            imo_s0=self.routes['imo_grading'],source_root=c.root,native_actor=c.root/'guarded_native_executor.py')
        co.firewall=Rev9ProbeFirewall(TRAIN,VAL)
        co.proposal=p/'h'
    def close(self):
        if self.co:
            self.co.close()
            write(self.project/'roles.private.json',self.co.records)
            self.co=None
    def measure(self,h):
        self.source.kind='candidate_train'
        self.progress(step=self.label+'_train')
        train=self.source.batch(TRAIN,h,self.co.execute)
        self.source.kind='candidate_validation'
        self.progress(step=self.label+'_validation')
        start=time.monotonic()
        val=self.source.batch(VAL,h,self.co.execute)
        if time.monotonic()-start>WALL['validation_aggregate']:raise TimeoutError('Validation deadline')
        self.current=dict(generation=self.number,training_aggregate=metric_rows(train),validation_aggregate=metric_rows(val))
        self.current_traces={x['task_id']:x['agent_trace'] for x in train if not x['passed']}
        self.history.append(self.current)
        self.results=dict(train=[r['passed'] for r in train],validation=[r['passed'] for r in val])
        return self.current['validation_aggregate']['pass_at_1']
    def inner(self,h,g,train,validation,number,*,timeout):
        assert tuple(train)==tuple(TRAIN) and tuple(validation)==tuple(VAL) and timeout==14400
        self.open(h,g,number)
        co=self.co
        evidence=self.source.initial_evidence(co.firewall,self.traces,'optimizer')
        self.progress(step=self.label+'_optimizer')
        actor=co._actor('optimizer',dict(arm=co.arm,self_edit=True,wall_seconds=timeout,
             system_prompt=self.common+self.prompts['inner_interface'],tools=tools_for('optimizer'),
             user_prompt=json.dumps(dict(round=number,aggregate_history=self.history,training_failures=evidence,
                                        training_task_ids=TRAIN),ensure_ascii=False)))
        self.c.broker.check()
        assert co.submitted and not co.active_runs and not self.source.error and not audit_harness(co.proposal)
        assert {'training_replay','training_fix_probe','validation_aggregate'}<=co.probe_success
        assert digest_tree(h)!=digest_tree(co.proposal)
        transfer_candidate(co.proposal,h)
        self.pending_h=h
        return dict(turns=actor['turns'],submitted=True,probes=sorted(co.probe_success),probe_counts={k:sum(r['name']==k for r in co.firewall.calls) for k in Rev9ProbeFirewall.LIMITS})
    def validate(self,h,validation,*,timeout):
        assert timeout==10800 and list(validation)==VAL
        return self.measure(h)
    def outer(self,g,number,score,*,timeout):
        co=self.co
        assert number==self.number and timeout==3600
        shutil.copytree(self.pending_h,co.proposal,symlinks=True)
        assert digest_tree(self.pending_h)==digest_tree(co.proposal)
        self.progress(step=self.label+'_outer')
        actor=co._actor('outer_meta',dict(arm=co.arm,self_edit=True,wall_seconds=timeout,
             system_prompt=self.common+self.prompts['outer_interface'],tools=tools_for('outer_meta'),
             user_prompt=json.dumps(dict(round=number,aggregate_history=self.history,
                 current_validation=score,probe_calls=co.firewall.calls,
                 training_failures=self.source.initial_evidence(co.firewall,self.traces,'outer_meta')),ensure_ascii=False)))
        assert co.outer_finished and not co.active_runs
        transfer_candidate(co.g,g)
        return dict(turns=actor['turns'],finished=True)
    def precommit(self,path,record):
        self.c.broker.check()
        co=self.co
        assert not co.active_runs and not co.runtime.active and not self.source.error
        pid=isolation_check(co.records,co.host_pid_namespace)
        write(path/'pid.json',pid)
        write(path/'roles.private.json',co.records)
        assert all(sum(r['role']==role for r in co.records)==int(self.number>0) for role in ('optimizer','outer_meta'))
        assert sum(r['role']=='executor' for r in co.records)==len(self.source.events)
        self.close()
        if record.get('admitted',True):self.traces=self.current_traces
        self.c.db.snapshot(path/DB)
        after=self.c.db.summary()
        info=dict(round=self.number,train_passed=sum(self.results['train']),validation_passed=sum(self.results['validation']),
                  calls=after['model_api_calls']-self.before['model_api_calls'],tokens=after['api_tokens']-self.before['api_tokens'],
                  total=after,seconds=round(time.monotonic()-self.started,3),grades=len(self.source.events),
                  **changes(self.prev_g,path/'g',path/f'g_{self.number}.diff'))
        write(path/'metrics.json',info)
        write(path/'private_resume.json',dict(history=self.history,traces=self.traces,serial=self.c.serial,
              results=self.results,role_count=len(co.records),split_sha256=SPLIT))
    def save(self,path,record,restored=False):
        if restored:
            assert path==self.checkpoints/'round-1' and record['round']==1
            assert not self.confirmed and self.co is None
            assert self.history==read(path/'private_resume.json')['history']
            assert self.c.db.summary()['model_api_calls']==self.c.calls_before_restore
            write(self.c.out/'round1_restore.json',dict(restored=True,recomputed_calls=0,
                h1_sha256=digest_tree(path/'h'),g1_sha256=digest_tree(self.prev_g),
                history_length=len(self.history),failed_traces=len(self.traces),
                validation_score=record['validation_score'],source_sha256=ROUND1_CHECKPOINT_SHA256))
            return
        assert record['round']==self.number and self.number in ROUNDS_ALLOWED
        after=self.c.db.summary()
        self.progress(step='publishing_'+self.label,**after)
        proof=commit(self.c.cfg,self.progress,self.label,path,[(self.folder,'grades')])
        self.confirmed.append(proof)
        self.prev_g=path/'g'
        write(self.c.out/'confirmed.json',self.confirmed)
        self.progress(step=self.label+'_committed',committed=self.number)
    def execute(self):
        h,g=self.h0,self.g0
        score=.2
        split=self.c.cfg['split']
        lineage=read(self.c.base/'receipt.json')['lineage']
        assert lineage==dict(seed=42,split_sha256=split['lineage_sha256'],h0_sha256=digest_tree(h),g0_sha256=digest_tree(g),baseline_score=score)
        slim=dict(seeds={'42':TRAIN},validation=VAL,lineage_sha256=split['lineage_sha256'])
        result=run_seed(self.checkpoints,seed=42,split=slim,h0=h,g0=g,baseline_score=score,
                        runtime=self,audits=(self.hard,self.soft),after_commit=self.save,target_rounds=3)
        assert len(result)==3 and len(self.confirmed)==2 and result[-1]['lineage']==lineage

def resume(ctx,raw):
    assert digest(raw)==ROUND1_CHECKPOINT_SHA256
    p=ctx.out/'checkpoints/round-1'
    assert inspect(raw,p)==122
    r=read(p/'receipt.json')
    assert r['lineage']==read(ctx.base/'receipt.json')['lineage']
    assert r['round']==1 and not r['admitted'] and r['validation_score']==.2
    assert digest_tree(p/'h')==r['h_sha256']==H0 and digest_tree(p/'g')==r['g_sha256']==G1
    v=read(p/'private_resume.json')
    assert v['split_sha256']==SPLIT and v['history'][:1]==ctx.private['history']
    assert [a['generation'] for a in v['history']]==[0,1] and v['traces']==ctx.private['traces']
    ctx.resumed=v
    ctx.calls_before_restore=ctx.db.summary()['model_api_calls']


def run(root,out,cfg,progress):
    verify(read(root/'authorization.json'))
    assert cfg['swe_cases']==TRAIN+VAL and set(cfg['rounds'])==set(LABELS)
    plan=read(root/'swe_source_plan.json')
    assert set(plan['cases'])==set(cfg['images'])==set(TRAIN+VAL)
    assert all(digest((root/f).read_bytes())==h for f,h in read(root/'frozen_hashes.json').items())
    assert cfg['hard_token_budget']==LIMIT and cfg['operation']==NAME
    db=Ledger(out/DB)
    ctx=runtime=None
    try:
        from phase2b_rev8_resume.codec import encode,ALIASES
        from phase2b_rev8_resume.native_executor import _EXECUTOR_TOOLS
        for role in MODELS:
            encode(role,ALIASES[role],dict(messages=[dict(role='user',content='schema')],tools=_EXECUTOR_TOOLS if role=='executor' else tools_for(role),max_tokens=4096))
        keys=receive(cfg,progress)
        progress(step='thinking_budget_preflight')
        broker=Broker(db,cfg['base_url'],keys.pop('bailian'),out/'provider',lambda:False)
        probe=broker.preflight(out/'thinking_budget_preflight.json')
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
        assert ctx.calls_before_restore==1
        broker.allowed=lambda:probe['passed'] and proof['adopted'] and proof['source_sha256']==QUARANTINED_BASELINE_SHA256
        runtime=Run(ctx,progress)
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
