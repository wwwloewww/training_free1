"""Controller-only post-run verification, conditional projections and evidence archive."""
import gzip
import statistics
from math import ceil
from .collect import *
from ..phase2c_p3_rock_hardening_v14.deliver import public_check, CREDENTIAL, SECRET

DELIVERY=SCOPE+'delivery/evidence.tar.gz'
REPORT=PUBLIC/'PHASE2C_1A_PREFLIGHT_REPORT.md'


def estimate():
    ramp=read(PUBLIC/'rock_concurrency_ramp.json')
    cap=ramp['recommended_rock_capacity']
    refs=read(PUBLIC.parent/'phase2c_0/phase2c_master_budget_plan.json')
    workload=refs['scenarios']['5+5']['phase2c_1']
    calibration=refs['calibration']
    assert refs['scenarios']['5+5']['per_round_executor_episode_counts']==dict(same_mix=18,at_probe_caps=26)
    expected=workload['same_workload_tokens_per_seed']
    high=ceil(workload['probe_cap_sensitivity_tokens_total']/3)
    budget=ceil(high*1.25/1e6)*1000000
    cases=read(PUBLIC/'source32_rock_audit.json')
    result=dict(status='awaiting_human_review',approved=False,phase2c_1b_authorized=False,
                authorizations=CLOSED,seeds=[42,43,44],arm=AUTH['arm'],models=MODELS,wall_seconds=WALL,
                seed_wisdom=False,temperature=0,enable_thinking=True,sdk_retries=0,automatic_retries=0,
                fallback=False,store_diff=False,source_split_sha256=SPLIT,
                recommended_rock_capacity=cap,target_concurrency=cap,minimum_success_fraction=None,
                original_threshold_capacity=ramp['original_threshold_capacity'],
                admission='Use each verified slot immediately. Keep unstarted cases queued, preserve all denominators. Never retry model calls.',
                observed_live_at_target=ramp['waves'][0]['verified_live'],
                projection_basis='Phase 2C-0 Rev12 5+5, 10 baseline and 6 x 18 SWE; no final validation included',
                hard_limit_basis='26 episodes/round sensitivity plus 25 percent rounded upward in millions',
                token_estimate_per_seed=expected,token_sensitivity_per_seed=high,
                proposed_hard_limit_per_seed=budget,proposed_hard_limit_three_seeds=3*budget,
                launch_blocks=['human_approval','separate_paid_authorization'],
                incomplete_source_rows=[r['case'] for r in cases['rows'] if not r['verified_live'] or r['case']==EXCLUDED],
                unmeasured=['provider pacing and quota','queue and initial setup','unplanned stalls and retries'],
                final_validation_included=False,**ZERO)
    if result['incomplete_source_rows']:
        result['launch_blocks'].append('approve_source_changes_and_verify_all_replacements')
    measured=ramp['waves'][0]
    assert measured['requested']==cap==128 and measured['verified_live']>0 and measured['remaining_active_instances']==0
    # Two separate clean sessions per episode. Validation and train batches cannot overlap across barriers.
    # q=5: one baseline wave per split and three 5-case batches plus three probe dependencies per round.
    fixed=calibration['one_round_seconds']-12*calibration['swe_episode_mean_seconds']
    assert fixed>0
    pace=measured['min_start_interval']
    def projection(seeds,measure):
        # A single globally paced admission stream. Restrict per-seed width to five.
        active=min(seeds, max(1,cap//5))
        width=min(5,cap//active)
        startup=measured['ready_seconds'][measure]
        success=measured['verified_fraction']
        # Do not replace failed model cases. Allow for startup losses before dispatch.
        extra=300*(1-success)/success
        def batch(n):
            seconds=0
            while n:
                take=min(n,width)
                seconds+=calibration['swe_episode_mean_seconds']+2*(startup+extra+(take*active-1)*pace)
                n-=take
            return seconds
        baseline=2*batch(5)
        each=fixed+3*batch(5)+3*batch(1)
        total=baseline+6*each
        return dict(parallel_seeds=active,useful_width_per_seed=width,aggregate_slot_ceiling=active*width,
                    startup_seconds=startup,global_min_start_interval=pace,per_seed_min_start_interval=round(active*pace,3),
                    coordinator_seconds_per_round=round(fixed,3),baseline_seconds=round(baseline),
                    round_seconds=round(each),hours=round(total*ceil(seeds/active)/3600,2),
                    validation_batch_seconds=round(batch(5)),fits_validation_rpc=batch(5)<WALL['validation_aggregate'])
    result.update(seed42=projection(1,'median'),three_seeds=projection(3,'median'),
                  seed42_p95_startup_scenario=projection(1,'p95'),three_seeds_p95_startup_scenario=projection(3,'p95'),
                  slot_model='Three independent five-case batches and three sequential probes per round. Two fresh sandboxes per episode. No overlap between rounds.',
                  clock_model='Historical end-to-end SWE time plus both new starts, pacing and startup-loss allowance; conservative, not a measured training duration.',
                  historical_swe_seconds=calibration['swe_episode_mean_seconds'])
    result['seed_parameters']=[dict(seed=seed,rounds=6,train_tasks=5,shared_validation=5,hard_token_cap=budget,
                                   rock_capacity=cap,capacity_scope='global',
                                   independent_cases_per_batch=result['three_seeds']['useful_width_per_seed'],
                                   min_start_interval=result['three_seeds']['per_seed_min_start_interval'],
                                   stagger_seconds=round((i%result['three_seeds']['parallel_seeds'])*pace,3),
                                   wave=i//result['three_seeds']['parallel_seeds']+1) for i,seed in enumerate((42,43,44))]
    return result


def verify_nested(raw,proof):
    assert digest(raw)==proof['sha256'] and len(raw)==proof['bytes']
    assert members(raw,proof)==proof['members']


def archive():
    scope()
    assert read(PUBLIC/'historical_integrity.json')['verified_after_execution']
    assert read(PUBLIC/'synthetic_restore.json')['recomputed_calls']==0
    gate()
    from . import control
    control.continuation()
    gate()
    final=read(PUBLIC/'final_process_shutdown.json')
    assert final['active_nebula_jobs']==final['remaining_active_instances']==final['remaining_encrypted_objects']==0
    tests('postrun')
    host_log=(WORK/'tools/host.log').read_bytes()
    assert re.search(rb'6 passed in ',host_log)
    process=subprocess.run([sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider',
                            '-o','consider_namespace_packages=true',str(LOCAL/'host_checks.py')],
                           cwd=ROOT,env=dict(clean_env(),PYTHONPATH=str(WORK/'tools')),umask=0o077,
                           stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=120,check=True)
    assert re.search(rb'6 passed in ',process.stdout)
    write(PUBLIC/'host_checks.json',dict(tests=6,postrun_tests=6,initial_sha256=digest(host_log),
                                        postrun_sha256=digest(process.stdout),**ZERO))
    write(PUBLIC/'phase2c_1b_launch_readiness.json',estimate())
    units={tag:read(WORK/(tag+'.json')) for tag in ('offline','bundled','postrun')}
    units['before_interruption']={tag:read(RUN/(tag+'.json')) for tag in ('offline','bundled')}
    write(PUBLIC/'unit_evidence.json',units)
    entries={'offline/host.log':host_log,'offline/host-postrun.log':process.stdout}
    for tag,row in units.items():
        if tag=='before_interruption':
            for prior,value in row.items():
                data=(RUN/(prior+'.log')).read_bytes()
                assert digest(data)==value['log_sha256']
                entries['offline/prior-'+prior+'.log']=data
            continue
        data=(WORK/(tag+'.log')).read_bytes()
        assert row['log_sha256']==digest(data) and all(row[k]==v for k,v in ZERO.items())
        entries['offline/'+tag+'.log']=data
    for p in PUBLIC.glob('*.json'):
        if p.name not in ('delivery_archive.json','local_storage_cleanup.json'):
            public_check(p)
            entries['results/'+p.name]=p.read_bytes()
    for p in LOCAL.rglob('*.py'):
        entries['controller/'+p.relative_to(LOCAL).as_posix()]=p.read_bytes()
    proofs={}
    for run in (FIRST,RUN,NEXT):
        raw,proof=worker(run)
        name=run.name+'/worker.tar.gz'
        entries[name]=raw
        proofs[name]=proof
        for f in ('intent.json','task.json','platform.json','cleanup.json','handoff.json','bundle/manifest.json'):
            p=run/f
            if p.exists():
                entries[run.name+'/'+f]=p.read_bytes()
        for f,h in read(run/'bundle/manifest.json').items():
            assert not f.startswith('private-')
            p=run/'bundle'/f
            assert digest(p.read_bytes())==h
            entries[run.name+'/submitted/'+f]=p.read_bytes()
    for n,v in entries.items():
        assert n in proofs or (not SECRET.search(v) and not CREDENTIAL.search(v)),n
    index={k:dict(bytes=len(v),sha256=digest(v)) for k,v in entries.items()}
    entries['MEMBER_SHA256.json']=json.dumps(index,sort_keys=True).encode()
    buf=io.BytesIO()
    with tarfile.open(fileobj=buf,mode='w') as t:
        for name,value in sorted(entries.items()):
            info=tarfile.TarInfo(name)
            info.size=len(value)
            t.addfile(info,io.BytesIO(value))
    payload=gzip.compress(buf.getvalue(),mtime=0)
    s=store()
    if not s.object_exists(DELIVERY):
        s.put_object(DELIVERY,payload,headers={'x-oss-forbid-overwrite':'true'})
    row=dict(key=DELIVERY,kind=NAME,bytes=len(payload),sha256=digest(payload),members=len(index),layout='delivery')
    _,actual=full_read(row,True)
    assert actual==payload and members(actual,row)==len(index)
    with tarfile.open(fileobj=io.BytesIO(actual)) as t:
        for name,proof in proofs.items():
            verify_nested(t.extractfile(name).read(),proof)
    receipt=dict(object_suffix=DELIVERY[len(PREFIX):],bytes=len(actual),sha256=digest(actual),members=len(index),
            oss_cli_full_readback_verified=True,all_member_sha256_verified=True,nested_worker_members_verified=True,
            workers=[dict(run=n.split('/')[0],sha256=p['sha256'],members=p['members']) for n,p in proofs.items()],
            **ZERO)
    write(PUBLIC/'delivery_archive.json',receipt)
    print(receipt,flush=True)


def cleanup_local():
    import oss2
    receipt=read(PUBLIC/'delivery_archive.json')
    proof=dict(receipt,key=DELIVERY,kind=NAME,layout='delivery')
    _,raw=full_read(proof,True)
    assert members(raw,proof)==receipt['members']
    with tarfile.open(fileobj=io.BytesIO(raw)) as t:
        for r in receipt['workers']:
            data=t.extractfile(r['run']+'/worker.tar.gz').read()
            verify_nested(data,dict(r,bytes=len(data),kind=NAME,layout='output'))
    assert not any('envelope' in obj.key for obj in oss2.ObjectIterator(store(),prefix=SCOPE))
    for service in (NAME,FIRST.name,RUN.name,JOB,NEXT.name,NEXT_JOB):
        proc=subprocess.run(['/usr/bin/security','find-generic-password','-s',service],env=clean_env(),capture_output=True,timeout=20)
        assert proc.returncode==44
    assert WORK.resolve()==ROOT/'work/round2_verse'/NAME and not WORK.is_symlink()
    assert set(p.name for p in WORK.iterdir())<={'tools',RUN.name,FIRST.name,NEXT.name,
        *(tag+'.'+ext for tag in ('offline','bundled','postrun') for ext in ('log','json'))}
    for p in WORK.iterdir():
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p)
        else:
            p.unlink()
    assert not list(WORK.iterdir())
    path=PUBLIC/'final_process_shutdown.json'
    write(path,dict(read(path),archived_shutdown_sha256=digest(path.read_bytes()),remaining_work_files=0,
                    remaining_keychain_items=0))
    write(PUBLIC/'local_storage_cleanup.json',dict(verified_delivery_sha256=receipt['sha256'],remaining_files=0,
                                                  after_cli_full_readback=True,**ZERO))


if __name__=='__main__':
    if sys.argv[1]=='archive':
        archive()
    elif sys.argv[1]=='cleanup':
        cleanup_local()
