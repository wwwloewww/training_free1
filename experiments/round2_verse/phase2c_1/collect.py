"""Recompute every gate from worker members, independently downloaded markers and live terminal checks."""
import math
from collections import Counter
from .control import *
from .gates import summary, parallel
from .rock_api import valid_lifetime

NEXT=WORK/'ramp-down'
NEXT_JOB='trainingfree1-2c1a-ramp-down'
NEXT_PREFIX=SCOPE+NEXT.name+'/'
FIRST=WORK/'source32-ramp'


def worker(folder):
    state=read(folder/'latest.json')
    assert state['terminal'] and all(state[k]==v for k,v in ZERO.items())
    proof=dict(state['artifact'],key=SCOPE+folder.name+'/results.tar.gz',kind=NAME,layout='output')
    _,raw=full_read(proof,True)
    assert members(raw,proof)==proof['members']
    return raw,proof


def verify_platform(expected='SUCCESS',folder=RUN,job=JOB):
    identifier=read(folder/'task.json')['task_id']
    rows=json.loads(cli('task','list','--job_name',job,'--output','json','--silent','--nebula_project','nebula_trial'))
    row,=rows
    assert row['task_id']==identifier and row['job_name']==job and row['status'].upper() in (('SUCCESS','SUCCESSFUL') if expected=='SUCCESS' else ('FAILED',))
    info=json.loads(cli('task','get',identifier,'-e','--output','json','--nebula_project','nebula_trial'))
    cfg=info['task_submit']['submit_job_config']
    assert cfg['algo_name']=='pytorch260' and cfg['script']=='worker.py' and cfg['scheduler_queue']=='nebula_dev'
    assert cfg['max_failover_times']==0 and int(info['application']['workerNum'])==1
    assert all(cfg['worker'][k]==v for k,v in dict(cpu_cores=12,gpu_cores=0,memory_m=24576,instance_num=1).items())
    assert all(v in cfg['sys_env'] for v in PIP_ENV.split(','))
    assert read(folder/'platform.json')['status']==expected
    assert read(folder/'intent.json')['manifest']==digest((folder/'bundle'/'manifest.json').read_bytes())
    assert read(folder/'handoff.json')['names']==['rock']
    return dict(task_id=identifier,status=expected,duration_seconds=row['duration'],cpu=12,gpu=0,
                queue='nebula_dev',algo='pytorch260',sys_env_verified=True,engine_mode='0644',
                credential_names=['rock'],**ZERO)


def terminal(registry):
    api_key=subprocess.check_output(['/usr/bin/security','find-generic-password','-s','rock-my_project',
              '-a',os.environ['USER'],'-w'],env=clean_env(),timeout=25).decode().strip()
    env=dict(clean_env(),ROCK_API_KEY=api_key,NO_PROXY='.alibaba-inc.com',no_proxy='.alibaba-inc.com')
    def invoke(*args):
        for attempt in range(4):
            try:
                raw=subprocess.run(['rockcli',*args,'-o','json'],env=env,capture_output=True,timeout=60,check=True).stdout
                return json.loads(raw),digest(raw)
            except (ValueError,subprocess.SubprocessError):
                if attempt==3:
                    raise
                time.sleep(2+attempt)
    def one(exp):
        assert re.fullmatch('phase2c-1a-[a-f0-9]{12}-[ab][0-9]+-[0-9]+-[123]',exp)
        sid=registry['created'].get(exp)
        result=dict(experiment_sha256=digest(exp.encode()))
        if sid:
            status,h=invoke('sandbox',sid,'status')
            assert (status['namespace'],status['experimentId'],status['sandboxId'])==('my_project',exp,sid)
            assert status['state'] in ('deleted','stopped','expired','failed') and status['isAlive'] is False
            result.update(state=status['state'],status_sha256=h,alive=False)
        doc,h=invoke('experiment',exp,'sandboxes','--status','RUNNING,PENDING')
        assert doc['namespace']=='my_project' and doc['experimentId']==exp and doc['pagination']['total']==0
        return dict(result,list_sha256=h,active_instances=0)
    return parallel(registry['experiments'],one,6)


def replacement(failures):
    frozen,split,ids=plan()
    used={v['case'] for v in frozen}
    qualified=read(PUBLIC.parent/'phase2a_preflight/compatibility_freeze.json')['rows']
    pools={r:{x['instance_id'] for x in qualified if x['domain']=='swe' and x['role']==r
              and x['status']=='qualified_single_container_offline'} for r in ('train','val')}
    assert [len(pools[k]) for k in ('train','val')]==[73,37]
    draft=[]
    for row in failures:
        role='train' if row['role']=='train' else 'val'
        label='phase2c1:train:'+str(row['seed']) if role=='train' else 'phase2c1:validation'
        pool=sorted(pools[role],key=lambda n:(sha256(f'{label}:{n}'.encode()).digest(),n))
        # Keep previously probed validation cases explicitly marked for scientific review.
        available=[ids[n] for n in pool if ids[n] not in used]
        choice=available[0]
        draft.append(dict(original=row['case'],replacement=choice,role=row['role'],seed=row['seed'],
                          slot=row['slot'],reason=row['outcome'],ranking_label=label,
                          prior_micro_validation=choice in prev.MICRO,
                          first_unprobed_alternative=next((c for c in available if c not in prev.MICRO),None),
                          requires_new_image_audit=True))
        used.add(choice)
    assert len(used)==32+len(draft)
    return dict(status='proposal_only',approved=False,applied=False,frozen_split_sha256=SPLIT,
                original_overlap=0,pairwise_overlap=0,pool_sizes=dict(train=73,val=37),draft=draft,
                v6_gate_only_substitute=prev.MICRO[2],v6_did_not_change_split=True,**ZERO)


def verify_point(row,mode,marker,local,receipt,prefix=PREFIX_RUN):
    expected=json.loads(receipt)
    assert all(row[k]==v for k,v in expected.items() if k not in ('streams','log_sha256'))
    assert expected['log_sha256']==digest(local)
    streams=expected['streams']
    out=marker.encode() if row['rw'] else b''
    assert local==out+b'\n'
    assert streams['stdout_sha256']==digest(out) and streams['stderr_sha256']==digest(b'')
    assert streams['stdout_bytes']==len(out) and streams['stderr_bytes']==0
    if row['rw']:
        assert streams['exit_code']==0 and row['marker_sha256']==digest(out)
    payload=receipt+b'\n'+local
    assert digest(payload)==row['checkpoint_sha256']
    proof=dict(key=prefix+'points/'+row['name']+'.bin',bytes=len(payload),sha256=digest(payload))
    for attempt in range(3):
        try:
            assert full_read(proof,True)[1]==payload
            return proof['sha256']
        except RuntimeError:
            if attempt==2:
                raise
            time.sleep(3)


def confirm(row,case,heads,registry,barrier=None):
    assert all(row[k]==case[k] for k in ('case','role','seed','slot'))
    assert row['image_digest']==case['image'].split('@')[1] and re.fullmatch('sha256:[0-9a-f]{64}',row['image_digest'])
    assert heads[row['case']]==row['base'] and re.fullmatch('[0-9a-f]{40}',row['base'])
    assert row['head_equal'] is (row['head']==row['base'])
    if row['head_equal']:
        assert row['upstream_commits']==0
    if row['isolated']:
        assert row['isolation']==dict(uid=65534,gid=65534,no_new_privs=1,capabilities=0,interfaces=['lo'],
                                     routes=0,probe_sha256=row['isolation']['probe_sha256'])
    assert row['verified_live'] is (row['outcome']=='passed')
    if row['verified_live']:
        assert row['rw'] and row['head_equal'] and row['isolated'] and row['ready_s'] is not None
        assert row['sid_sha256']==digest(registry['created'][row['experiment']].encode())
        if barrier is not None:
            assert row['submitted']+row['ready_s']<=barrier+.001<=row['alive_confirmed']+.001
    assert len(row['attempts']) in ((1,2,3) if barrier is None else (1,))
    assert row['experiment']==row['attempts'][-1]['experiment']
    for n,a in enumerate(row['attempts']):
        exp=a['experiment']
        assert a['attempt']==n+1 and exp in registry['experiments']
        if n<len(row['attempts'])-1:
            assert a['reclaimed_verified_zero']
        assert a['submitted_monotonic']==registry['starts'].get(exp)
        if a['outcome']=='running':
            assert valid_lifetime(a['auto_clear_seconds']) and a['disk_observed']=='20g'
            assert a['elapsed_seconds'] <= (420 if barrier is None else 300)+.001
    assert row['reply_s']==registry['first_reply'].get(row['experiment'])
    assert row['submitted']==registry['starts'].get(row['experiment'])


def collect():
    import oss2
    from .reconcile import recover,api_terminal
    from . import control
    previous_cfg=gate()
    old=read(PUBLIC/'ramp_interruption.json')
    assert verify_platform('FAILED')==old['platform']
    raw_old,proof_old=worker(RUN)
    assert proof_old['sha256']==old['artifact_sha256']
    with tarfile.open(fileobj=io.BytesIO(raw_old)) as t:
        rows=json.load(t.extractfile('output/audit.json'))
        initial=recover(t)
        old_heads=json.load(t.extractfile('output/heads.json'))
        previous_registry=json.load(t.extractfile('output/registry.private.json'))
    control.continuation()
    cfg=gate()
    platform=verify_platform(folder=NEXT,job=NEXT_JOB)
    assert read(NEXT/'cleanup.json')['remaining']==0
    files=[obj.key for obj in oss2.ObjectIterator(store(),prefix=SCOPE)]
    assert not any(k.endswith('envelope.json') for k in files)
    assert read(RUN/'cleanup.json')['remaining']==0
    raw,proof=worker(NEXT)
    first,prior=worker(FIRST)
    assert prior['sha256']==read(PUBLIC/'credential_timeout.json')['artifact']['sha256']
    with tarfile.open(fileobj=io.BytesIO(first)) as t:
        prior_heads=json.load(t.extractfile('output/heads.json'))
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        def data(n):
            return t.extractfile('output/'+n).read()
        def item(n):
            return json.loads(data(n+'.json'))
        registry=item('registry.private')
        heads=item('heads')
        assert heads==old_heads==prior_heads and len(heads)==32
        assert item('summary')['exit_code']==0 and item('summary')['manifest']==read(NEXT/'intent.json')['manifest']
        assert all(item('summary')[k]==v for k,v in ZERO.items())
        assert item('shutdown')['remaining_active_instances']==0
        assert item('audit')==[]
        all_rows=[]
        approved=[c for c,r in zip(cfg['plan'],rows) if r['verified_live'] and r['case']!=EXCLUDED]
        ramp=item('ramp')
        chosen=None
        for i,stats in enumerate(ramp['waves']):
            n=LEVELS[i]
            assert chosen is None and stats['label']=='b'+str(n)
            if i==0:
                assert stats==cfg['resume']['prior'] and not stats['passed']
                continue
            batch=item('b'+str(n))
            assert len(batch)==n
            measured=summary(batch,0)
            assert all(stats[k]==v for k,v in measured.items())
            for j,row in enumerate(batch):
                confirm(row,approved[j%len(approved)],heads,registry,stats['barrier_monotonic'])
            all_rows.extend(batch)
            if measured['passed']:
                chosen=n
        assert chosen==ramp['recommended_rock_capacity'] and (chosen or len(ramp['waves'])==len(LEVELS))
        attempts=[a for r in all_rows for a in r['attempts']]
        assert len(set(registry['created'].values()))==len(registry['created'])
        assert sorted(a['experiment'] for a in attempts)==sorted(set(registry['experiments']))
        assert len(attempts)==len(registry['experiments'])==item('shutdown')['total']
        for group,min_gap in ((all_rows,.8),):
            times=sorted(a['submitted_monotonic'] for r in group for a in r['attempts'] if a['submitted_monotonic'] is not None)
            assert all(b-a>=min_gap-.002 for a,b in zip(times,times[1:]))
        tasks=[(r,r['role'],digest((r['name']+cfg['run_id']).encode()),data(r['name']+'.private.log'),
                data(r['name']+'.receipt.json'),NEXT_PREFIX) for r in all_rows]
    assert set(k for k in files if k.startswith(NEXT_PREFIX+'points/'))=={NEXT_PREFIX+'points/'+r['name']+'.bin' for r in all_rows}
    points=parallel(tasks,lambda args:verify_point(*args),6)
    assert len(set(points))==len(points)
    print('verified independent checkpoints',len(points),flush=True)
    end=api_terminal(registry,cfg)
    write(PUBLIC/'ramp_down_terminal.json',end)
    prior_terminal=api_terminal(previous_registry,previous_cfg)
    write(PUBLIC/'source32_final_terminal.json',prior_terminal)
    end=prior_terminal+end
    all_rows=rows+initial+all_rows
    assert all(r['active_instances']==0 for r in end)
    group={}
    for role in ('train','shared_validation','final_validation'):
        subset=[r for r in rows if r['role']==role]
        group[role]=dict(total=len(subset),head_equal=sum(r['head_equal'] for r in subset),
                         isolated=sum(r['isolated'] for r in subset),rw=sum(r['rw'] for r in subset),
                         passed=sum(r['verified_live'] for r in subset))
    failures=[r for r in rows if not r['verified_live'] or r['case']==EXCLUDED]
    def light(row):
        return {k:v for k,v in row.items() if k not in ('experiment','attempts','submitted','alive_confirmed')} | dict(
            startup_attempts=len(row['attempts']),cli_verified=True,remaining_active_instances=0)
    write(PUBLIC/'source32_rock_audit.json',dict(groups=group,rows=list(map(light,rows)),frozen_split_sha256=SPLIT,
          additional_exceptions=[r['case'] for r in failures if r['case']!=EXCLUDED],quarantined=EXCLUDED,
          procat_role='final_validation',procat_slot_zero_based=11,remaining_active_instances=0,**ZERO))
    write(PUBLIC/'source32_replacement_proposal.json',replacement(failures))
    assert ramp['waves'][0]['requested']==128 and ramp['waves'][0]['verified_live']==112
    ramp.update(original_threshold_capacity=chosen,recommended_rock_capacity=128,
                target_concurrency=128,require_full_wave=False,minimum_success_fraction=None,
                policy='User override after submission. Use all available verified slots up to 128. Original pass flags only describe the submitted diagnostic.',
                keep_failed_tasks_pending=True)
    write(PUBLIC/'rock_concurrency_ramp.json',dict(ramp,diagnostic_threshold=.95,timeout_seconds=300,
          cluster_throttle_definition='At least 10 percent of slots reporting pull or API throttling',
          median_definition='median of observed running times, P95 nearest rank',remaining_active_instances=0))
    write(PUBLIC/'ramp_slot_checks.json',list(map(light,all_rows[32:])))
    write(PUBLIC/'final_process_shutdown.json',dict(platform=platform,rock_experiments=len(end),
          created=len(registry['created'])+len(previous_registry['created']),active_nebula_jobs=0,remaining_active_instances=0,
          independent_checkpoints_verified=len(points)+160,remaining_encrypted_objects=0,
          authorizations=CLOSED,stop_errors=len(registry['stop_errors'])+old['stop_errors'],**ZERO))
    print(group,chosen,len(end),flush=True)


if __name__=='__main__':
    collect()
