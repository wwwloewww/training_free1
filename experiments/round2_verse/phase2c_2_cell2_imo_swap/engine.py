"""Single job. Cloud ACK is required before the next unit, including for S0."""
from swap import *
from phase2b_rev8_resume.restore_imo_inputs import restore
from phase2b_rev8_resume.credential_envelope import keypair,open_envelope
from meter import Ledger,Proxy
import time,urllib.error,tempfile
from checkpoint import ack

def credential(cfg,progress):
    priv,pub=keypair()
    progress(step='awaiting_credentials',pem=pub.decode(),nonce=cfg['nonce'],run_id=cfg['run_id'])
    end=time.monotonic()+1800
    key=None
    while time.monotonic()<end:
        try:
            with ack.request(cfg['envelope']) as s:encrypted=json.load(s)
        except urllib.error.HTTPError as e:
            if e.code!=404:raise
            if key:return key
        else:
            if not key:
                key=open_envelope(encrypted,priv,pub,cfg['run_id'],cfg['nonce'])
                progress(step='received',pem=None,model_key_read=True,received=True)
        time.sleep(3)
    raise TimeoutError()

def run(root,out,cfg,progress):
    check(root)
    adapter=IMOGradingAdapter(root/'frozen-imo-split-manifest.json',root/'pinned-evaluators')
    raw=root/'trusted-csv'
    receipt=restore(dict(model_calls_allowed=False,hard_token_budget=0,prepared_inputs_get=cfg['input']),read(root/'imo_input_restore_plan.json'),raw)
    write(out/'restore.json',receipt)
    ids=[adapter.load_partition(role,raw/name) for role,name in [('imo_swap_train','train.csv'),('imo_swap_validation','val.csv')]]
    for k in ids[0]+ids[1]:adapter.public_task(k).serialize()
    assert [sha((raw/p).read_bytes()) for p in ('train.csv','val.csv')]==CSV
    trial=adapter.grade_many(ids[0][:2],{k:'incorrect' for k in ids[0][:2]})
    assert trial['grader_llm_calls']==0
    tool=ack.install(cfg['tool'],root)
    seed=out/'immutable-s0-imo';make_seed(root,seed)
    # Do not rely on source-archive permission bits or transport of empty directories.
    for arm in ARM:
        g=root/'coaches'/arm
        for name in ('skills','teacher_code'):
            (g/name).mkdir(exist_ok=True)
            (g/name).chmod(0o755)
        for p in g.rglob('*'):
            if p.is_file():p.chmod(0o644)
        system(root,arm)
    write(out/'preflight.json',dict(api_tokens=0,csv=CSV,roles=[len(i) for i in ids],seed=tree(seed),trees=read(root/'trees.json'),offline_grader_pid=trial['evaluator_pid'],injection=[0,2231,329]))
    shutil.copytree(root/'coaches',out/'coaches')
    # Verify physical no-network mounts and PID1 before requesting any credential.
    dry=Proxy(out/'dry',None,cfg['base'],None)
    dry.failed.set()
    for index,arm in enumerate(ARM):
        job=out/('init'+str(index));job.mkdir()
        co=Rails(job,root,dry,seed,arm,adapter,ids,job)
        co.swap_proposal=shutil.copytree(seed,job/'h')
        try:
            co._actor('optimizer',{},initialize_only=True)
            co._actor('executor',dict(domain='imo_grading'),initialize_only=True)
            validate(co.records,co.host_pid_namespace)
            write(job/'lifetimes.json',co.records)
            assert not any(dry.counts.values())
        finally:co.close()
    db=Ledger(out/'ledger.sqlite')
    rows=[];acks={}
    def save():
        write(out/'summary.json',dict(rows=rows,acks=acks,usage=db.summary()))
    try:
        # The key can only be acquired after restoring both approved partitions.
        broker=Proxy(out/'provider',credential(cfg,progress),cfg['base'],db)
        progress(step='micro',handoff_complete=True)
        broker.micro();save()
        baseline=None
        for arm,r in [(ARM[0],0)]+[(a,i) for a in ARM for i in (1,2,3)]:
            label=arm+'-R'+str(r) if r else 'S0'
            broker.stage=arm if r else 'S0';broker.generation=r
            progress(step=label,**db.summary())
            if r==1:
                dest=out/('start-'+arm)
                proof=checkpoint.resume(baseline,dest)
                assert proof['retained_tree']==S0
                write(out/(arm+'-restore.json'),proof)
                previous=dest/'retained';state=read(dest/'state.json')
            if not r:previous=seed;state={'history':[]}
            stage=out/'states'/label;stage.mkdir(parents=True)
            job=out/('j'+str(len(rows)));job.mkdir();job.chmod(0o711)
            co=Rails(job,root,broker,seed,arm,adapter,ids,stage)
            try:
                row=step(co,root,arm,r,previous,state,seed)
                broker.guard()
                assert not co.active_runs and not co.runtime.active
            finally:
                co.close()
                write(stage/'roles.json',co.records)
            row['isolation']=validate(co.records,co.host_pid_namespace)
            assert identity(co.g)==read(root/'trees.json')[ARM.index(arm)]
            ev=[x for x in db.export()['events'] if x['stage']==broker.stage and x['generation']==r]
            assert all(x['state']=='settled' for x in ev)
            row['usage']=totals(ev)
            assert row['usage']['executor']['calls']==100+sum(p['n'] for p in row['probes'])
            assert row['usage']['outer_meta']['calls']==0
            row['tokens']=sum(x['used'] for x in ev)
            rows.append(row)
            u=db.summary()
            assert not u['unknown_requests'] and not u['bound_violations']
            state.update(label=label,retained_tree=row['retained_tree'],tokens=u['api_tokens'],calls=u['model_api_calls'],arm=arm if r else 'S0',generation=r,seed=42,completed=rows.copy(),g_hashes=read(root/'trees.json'))
            write(stage/'state.json',state)
            db.snapshot(stage/'ledger.sqlite')
            check(root);save()
            data=checkpoint.pack(stage)
            acks[label]=checkpoint.commit(cfg['points'][label],tool,data,label)
            save()
            progress(step=label+'-ack',committed=len(acks),**u)
            if not r:
                baseline=data
                assert gate(row['train']) and gate(row['validation']), 'baseline gate'
            previous=stage/'retained'
        assert len(acks)==10
    finally:
        save()
        db.db.close()
        check(root)
        assert [sha((raw/p).read_bytes()) for p in ('train.csv','val.csv')]==CSV
        write(out/'terminal.json',dict(frozen_verified=True,csv=CSV,model_key_read=True if (out/'provider').exists() else False))
        shutil.rmtree(raw)
