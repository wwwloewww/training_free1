"""Only trusted fixed markers, never candidate code, in both preflight gates."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import math
import statistics
import time
import threading
import re
if __package__:
    from .policy import *
    from .rock_session import ROCKContainerSession
    from .rock_api import RockAPI
    from .durable import commit_log, upload_checkpoint
else:
    from policy import *
    from rock_session import ROCKContainerSession
    from rock_api import RockAPI
    from durable import commit_log, upload_checkpoint


def load_heads(cfg):
    from phase2b_rev8_resume.task_cache import restore_members
    groups={}
    for row in cfg['plan']:
        groups.setdefault(row['record']['object_key'],[]).append(row)
    def recover(item):
        key,rows=item
        wanted={r['record']['member']:{} for r in rows}
        assert len(wanted)==len(rows)
        data=restore_members(cfg['sources'][key],rows[0]['record'],wanted)
        for row in rows:
            obj=json.loads(data[row['record']['member']])
            assert digest(json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())==row['canonical']
            row['base']=obj['base_commit']
            assert re.fullmatch('[a-f0-9]{40}',row['base'])
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(recover,groups.items()))


def summary(rows, remaining):
    def stats(field):
        values=sorted(r[field] for r in rows if r.get(field) is not None)
        return dict(median=round(statistics.median(values),3),p95=round(values[math.ceil(len(values)*.95)-1],3)) if values else dict(median=None,p95=None)
    n=len(rows)
    ok=sum(r.get('verified_live',False) for r in rows)
    rate=sum(bool(r['rate_limited']) for r in rows)
    pending=sum(r['outcome']=='pending_timeout' for r in rows)
    avalanche=rate>=math.ceil(.10*n)
    return dict(requested=n,submitted=sum(r.get('submitted') is not None for r in rows),
                ready=sum(r.get('ready_s') is not None for r in rows),verified_live=ok,verified_fraction=ok/n,
                pending_timeout=pending,pending_timeout_rate=pending/n,
                rate_limited=rate,pull_rate_limited=sum(r['pull_rate_limited'] for r in rows),
                errors=dict(Counter(r['outcome'] for r in rows if r['outcome']!='passed')),
                first_reply_seconds=stats('reply_s'),ready_seconds=stats('ready_s'),
                remaining_active_instances=remaining,cluster_throttling=avalanche,
                passed=ok>=math.ceil(.95*n) and remaining==0 and not avalanche)


def ramp(run_wave):
    waves=[]
    choice=None
    for n in LEVELS:
        info=run_wave(n)
        waves.append(info)
        assert info['requested']==n
        if info['remaining_active_instances']!=0:
            raise RuntimeError('Unverified reclamation')
        if info['passed']:
            choice=n
            break
    return dict(waves=waves,recommended_rock_capacity=choice,**ZERO)


def parallel(items,fn,limit):
    with ThreadPoolExecutor(min(limit,len(items)) or 1) as pool:
        return list(pool.map(fn,items))


def ensure_empty(api,experiments):
    def check(exp):
        for attempt in range(8):
            try:
                sid=api.created.get(exp)
                if sid:
                    st=api.status(sid)
                    assert (st['namespace'],st['experimentId'],st['sandboxId'])==('my_project',exp,sid)
                    if st['state'] not in api.TERMINAL or st['isAlive'] is not False:
                        raise RuntimeError('Not terminal')
                if api.list_active(exp):
                    raise RuntimeError('Not empty')
                return 0
            except (RuntimeError,TimeoutError):
                if attempt==7:
                    raise
                if exp in api.submitted:
                    try:
                        api.close_experiment(exp)
                    except (RuntimeError,TimeoutError):
                        pass
                time.sleep(3)
    return sum(parallel(experiments,check,4))


def wave(api, cases, label, output, cfg, progress):
    audit=label.startswith('a')
    width=len(cases)
    assert (audit and width<=6) or (not audit and width in LEVELS)
    api.min_start_interval=AUTH['audit_interval' if audit else 'ramp_interval']
    slots=threading.BoundedSemaphore(width)
    offset=len(api.all_experiments)
    rows=[]
    sessions=[]
    for i,c in enumerate(cases):
        name=f'{label}-{i}'
        exp='phase2c-1a-'+cfg['run_id'][-12:]+'-'+name
        rows.append(dict(name=name,case=c['case'],role=c['role'],seed=c['seed'],slot=c['slot'],
                         image_digest=c['image'].split('@')[1],base=c['base'],verified_live=False,
                         outcome='unstarted',head_equal=False,rw=False,isolated=False))
        sessions.append(ROCKContainerSession(api,c['image'],c['base'],slots,start_timeout=420 if audit else 300,
                        max_start_attempts=3 if audit else 1,command_timeout=90,scrub_git=False,
                        purpose=dict(marker_only=True,experiment_prefix=exp)))
    reports=tuple(zip(sessions,rows))
    def start(pair):
        env,row=pair
        try:
            env.start()
            row.update(isolated=True,isolation=env.isolation)
            env.step='marker'
            marker=digest((row['name']+cfg['run_id']).encode())
            code,out,err=env._logged("umask 077; printf '%s' "+marker+" >/tmp/swe-home/probe && cat /tmp/swe-home/probe")
            assert code==0 and out==marker and not err
            row.update(marker_sha256=digest(out.encode()),rw=True)
            row['outcome']='passed' if env.head==env.actual else 'head_mismatch'
        except Exception as exc:
            row.update(outcome=env.step+'_'+type(exc).__name__,error_type=type(exc).__name__)
        finally:
            attempts=env.startup_attempts
            exp=env.experiment
            last=attempts[-1] if attempts else {}
            if last.get('outcome') in ('pending_timeout','terminal','transient'):
                row['outcome']=last['outcome']
            obs=api.observations.get(exp,{})
            pull=any(a['pull_rate_limited'] or a['experiment'] in api.pull_limits for a in attempts)
            limited=pull or any(a['experiment'] in api.limits for a in attempts)
            head=getattr(env,'actual',None)
            ahead=getattr(env,'ahead','')
            row.update(experiment=exp,attempts=attempts,head=head,head_equal=head==env.head,
                       upstream_commits=int(ahead) if ahead.isdigit() else None,
                       submitted=api.start_times.get(exp),reply_s=api.first_reply.get(exp),
                       ready_s=obs.get('elapsed_seconds') if last.get('outcome')=='running' else None,
                       rate_limited=limited,pull_rate_limited=pull,
                       sid_sha256=digest(api.created[exp].encode()) if exp in api.created else None)
    def verify_live(pair):
        env,row=pair
        if row['outcome']!='passed':
            return
        try:
            env.verify_live(api.status(env.sid))
            row.update(verified_live=True,alive_confirmed=time.monotonic())
        except Exception as exc:
            row['outcome']='liveness_'+type(exc).__name__
    def checkpoint(pair):
        env,row=pair
        name=row['name']
        raw=b'' if not row['rw'] else digest((name+cfg['run_id']).encode()).encode()
        streams=env.receipts[-1] if row['rw'] else dict(stdout_bytes=0,stderr_bytes=0,
                stdout_sha256=digest(b''),stderr_sha256=digest(b''),exit_code=None)
        row['checkpoint_sha256']=commit_log(output,name,raw,b'',streams,dict(row),
                                            lambda k,b:upload_checkpoint(cfg['checkpoints'][k],b))
    def close(pair):
        env,row=pair
        try:
            env.close()
        except Exception as exc:
            row['close_error']=type(exc).__name__
        return True
    progress(step=label,requested=width)
    try:
        parallel(reports,start,width)
        barrier=time.monotonic()
        parallel(reports,verify_live,12)
        parallel(reports,checkpoint,12)
    finally:
        parallel(reports,close,4)
        experiments=api.all_experiments[offset:]
        remaining=ensure_empty(api,experiments)
        write(output/(label+'.json'),rows)
    assert remaining==0
    result=dict(summary(rows,remaining),barrier_monotonic=barrier,experiments=len(experiments),
                label=label,min_start_interval=api.min_start_interval)
    progress(step=label+'_released',verified=result['verified_live'],remaining=remaining)
    return result,rows


def run(cfg,api,output,progress):
    cases=cfg['plan']
    selected=[]
    verified=[]
    try:
        resume=cfg.get('resume')
        if resume:
            prior=resume['prior']
            assert prior['requested']==128 and not prior['passed'] and prior['remaining_active_instances']==0
            assert all(resume[k]==v for k,v in ZERO.items())
            verified=[c for c in cases if c['case'] in resume['verified']]
            assert [c['case'] for c in verified]==resume['verified'] and len(verified)==25
            assert EXCLUDED not in resume['verified']
        for first in (() if resume else range(0,32,6)):
            stats,rows=wave(api,cases[first:first+6],f'a{first}',output,cfg,progress)
            selected.extend(rows)
            verified.extend(c for c,row in zip(cases[first:first+6],rows)
                            if row['verified_live'] and c['case']!=EXCLUDED)
        assert (resume or len(selected)==32) and verified
        write(output/'audit.json',selected)
        def run_wave(n):
            if resume and n==128:
                return prior
            chosen=[verified[i%len(verified)] for i in range(n)]
            stats,_=wave(api,chosen,f'b{n}',output,cfg,progress)
            return stats
        results=ramp(run_wave)
        write(output/'ramp.json',results)
    finally:
        write(output/'registry.private.json',dict(experiments=api.all_experiments,created=api.created,
              starts=api.start_times,first_reply=api.first_reply,observations=api.observations,stop_errors=api.stop_errors))
        remaining=ensure_empty(api,api.all_experiments)
        write(output/'shutdown.json',dict(remaining_active_instances=remaining,total=len(api.all_experiments),**ZERO))
