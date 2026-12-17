"""Resume verification from independent receipts after an interrupted shutdown."""
from .collect import *
from .rock_api import RockAPI


def api_terminal(registry,cfg):
    key=subprocess.check_output(['/usr/bin/security','find-generic-password','-s','rock-my_project',
              '-a',os.environ['USER'],'-w'],env=clean_env(),timeout=25).decode().strip()
    api=RockAPI(key,cfg['user_id'])
    api.created.update(registry['created'])
    api.submitted.update(registry['starts'])
    def one(exp):
        assert exp.startswith('phase2c-1a-'+cfg['run_id'][-12:]+'-')
        sid=api.created.get(exp)
        for i in range(8):
            try:
                active=api.list_active(exp)
                result=dict(experiment_sha256=digest(exp.encode()),active_instances=0)
                if sid:
                    s=api.status(sid)
                    assert (s['namespace'],s['sandboxId'],s['experimentId'])==('my_project',sid,exp)
                    if s['state'] not in api.TERMINAL or s['isAlive'] is not False or active:
                        print('reclaim',result['experiment_sha256'][:10],flush=True)
                        api.close_experiment(exp)
                        continue
                    result.update(alive=False,state=s['state'],status_sha256=digest(json.dumps(s,sort_keys=True).encode()))
                assert not active
                return result
            except (RuntimeError,TimeoutError):
                time.sleep(2+i)
        raise RuntimeError('Could not prove shutdown')
    return parallel(registry['experiments'],one,4)


def recover(t):
    def data(n):
        return t.extractfile('output/'+n).read()
    batch=[]
    for i in range(128):
        name=f'b128-{i}'
        raw=data(name+'.receipt.json')
        row=json.loads(raw)
        assert row['name']==name
        row.pop('streams')
        row.pop('log_sha256')
        row['checkpoint_sha256']=digest(raw+b'\n'+data(name+'.private.log'))
        batch.append(row)
    return batch


if __name__=='__main__':
    cfg=gate()
    raw,proof=worker(RUN)
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        registry=json.load(t.extractfile('output/registry.private.json'))
        batch=recover(t)
        print(summary(batch,None),flush=True)
        print(Counter(x['outcome'] for x in batch),flush=True)
        assert len(registry['created'])==len(registry['experiments'])==175
        end=api_terminal(registry,cfg)
        write(PUBLIC/'terminal_checks.json',end)
        print('verified',len(end),flush=True)


def previous():
    from . import control
    assert RUN.name=='source32-ramp-r2'
    cfg=gate()
    raw,proof=worker(RUN)
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        def item(n):
            return json.load(t.extractfile('output/'+n+'.json'))
        registry=item('registry.private')
        heads=item('heads')
        rows=item('audit')
        assert len(rows)==32 and rows==sum([item('a'+str(i)) for i in range(0,32,6)],[])
        assert item('summary')['exit_code']==1 and item('summary')['manifest']==read(RUN/'intent.json')['manifest']
        assert item('failure')[-1]['function']=='_request' and any(x['function']=='ensure_empty' for x in item('failure'))
        for r,c in zip(rows,cfg['plan']):
            confirm(r,c,heads,registry)
        approved=[c for c,r in zip(cfg['plan'],rows) if r['verified_live'] and r['case']!=EXCLUDED]
        batch=recover(t)
        # Receipts precede all teardown. Every liveness observation follows completion of the final start.
        barrier=min(r['alive_confirmed'] for r in batch if r['verified_live'])
        for i,r in enumerate(batch):
            confirm(r,approved[i%len(approved)],heads,registry,barrier)
        all_rows=rows+batch
        tasks=[(r,r['role'],digest((r['name']+cfg['run_id']).encode()),t.extractfile('output/'+r['name']+'.private.log').read(),
            t.extractfile('output/'+r['name']+'.receipt.json').read()) for r in all_rows]
    attempts=[a for r in all_rows for a in r['attempts']]
    assert sorted(a['experiment'] for a in attempts)==sorted(set(registry['experiments']))
    for group,gap in ((rows,8.0),(batch,.8)):
        times=sorted(a['submitted_monotonic'] for r in group for a in r['attempts'])
        assert all(b-a>=gap-.002 for a,b in zip(times,times[1:]))
    assert len(set(parallel(tasks,lambda args:verify_point(*args),6)))==160
    print('prior points verified',flush=True)
    end=read(PUBLIC/'terminal_checks.json')
    assert sorted(r['experiment_sha256'] for r in end)==sorted(digest(e.encode()) for e in registry['experiments'])
    assert len(end)==175 and all(r['active_instances']==0 and r['alive'] is False for r in end)
    stats=dict(summary(batch,0),barrier_monotonic=barrier,experiments=128,label='b128',min_start_interval=.8,
               recovery='independent live receipts and controller shutdown check',barrier_basis='earliest confirmed alive after last completed start')
    assert not stats['passed'] and stats['verified_live']==112
    job=verify_platform('FAILED')
    receipt=dict(platform=job,artifact_sha256=proof['sha256'],failure='ensure_empty search transport or JSON error',
                 checkpoints=160,experiments=len(end),stop_errors=len(registry['stop_errors']),remaining_active_instances=0,
                 terminal_sha256=digest((PUBLIC/'terminal_checks.json').read_bytes()),**ZERO)
    write(PUBLIC/'ramp_interruption.json',receipt)
    write(PUBLIC/'resume_gate.json',dict(verified=[c['case'] for c in approved],prior=stats,receipt_sha256=digest((PUBLIC/'ramp_interruption.json').read_bytes()),**ZERO))
    print(job,flush=True)
