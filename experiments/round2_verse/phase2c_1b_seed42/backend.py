"""All private scoring stays here. Expose only agent traces on train, scalars on shared validation."""
import threading,time,uuid,shutil
from concurrent.futures import ThreadPoolExecutor
from contract import *
from durable import grade,upload_checkpoint
from rock_session import ROCKContainerSession
from phase2b_rev8_resume.experiment_backend import Backend,metric_rows
from phase2b_rev8_resume.rev12_coordinator import audit_harness
from rock_api import RockAPI

class API(RockAPI):
    def _request(self,endpoint,*args,**kw):
        # Only repeat idempotent lifecycle reads. Never replay starts, commands or model requests.
        for i in range(4):
            try:return super()._request(endpoint,*args,**kw)
            except RuntimeError as e:
                if endpoint not in ('actions/search','get_status') or i==3 or '429' in str(e):raise
                time.sleep(2+i)

def cleared(api):
    for exp in list(api.all_experiments):
        sid=api.created.get(exp)
        for i in range(3):
            try:
                if sid:
                    st=api.status(sid)
                    assert (st['namespace'],st['experimentId'],st['sandboxId'])==('my_project',exp,sid)
                    if st['state'] not in api.TERMINAL or st['isAlive'] is not False:raise RuntimeError('Alive')
                if api.list_active(exp):raise RuntimeError('Active')
                break
            except RuntimeError:
                if i==2:raise
                if exp in api.submitted:api.close_experiment(exp)
    return 0

def gate_ok(doc):
    rows=doc['rows']
    return (doc['model_api_calls']==doc['api_tokens']==doc['remaining_active_instances']==0 and
            [r['case'] for r in rows]==GATE and all(r['head_equal'] and r['isolated'] and r['rw'] and
            r['closed'] and r['digest_verified'] and 1<=len(r['attempts'])<=5 for r in rows))

def gate0(ctx):
    def one(case):
        row=dict(case=case,head_equal=False,isolated=False,rw=False,closed=False,digest_verified=False)
        env=ctx.session(case,'gate',case,False)
        try:
            env.start()
            row.update(head=env.actual,base_commit=env.head,head_equal=env.head==env.actual,
                       isolation=env.isolation,isolated=True,digest_verified=True,image_digest=env.image.split('@')[1])
            marker=digest((case+ctx.cfg['run_id']).encode())
            code,out,err=env._logged("umask 077; printf '%s' "+marker+" >/tmp/swe-home/probe && cat /tmp/swe-home/probe")
            assert code==0 and not err and out==marker
            row.update(rw=True,readback_sha256=digest(out.encode()))
        except Exception as error:
            row.update(error=type(error).__name__,step=env.step,observed_head=getattr(env,'actual',None))
        finally:
            row['attempts']=env.startup_attempts
            try:
                env.close()
                row['closed']=True
            except Exception as e:row['cleanup_error']=type(e).__name__
        return row
    with ThreadPoolExecutor(3) as pool:rows=list(pool.map(one,GATE))
    result=dict(rows=rows,remaining_active_instances=None,api_tokens=0,model_api_calls=0)
    try:result['remaining_active_instances']=cleared(ctx.api)
    finally:
        result['passed']=gate_ok(result)
        write(ctx.out/'gate0_shared_val3_audit.json',result)
    return result

class Context:
    def __init__(self,root,out,cfg,api,records):
        self.root,self.out,self.cfg,self.api,self.records=root,out,cfg,api,records
        self.slots=threading.BoundedSemaphore(128)
        self.serial=0
        self.lock=threading.Lock()
    def session(self,case,stage,slot,scrub):
        assert case in TRAIN+VAL
        return ROCKContainerSession(self.api,self.cfg['images'][case],self.records[case]['base_commit'],self.slots,
            command_timeout=1800 if stage=='grader' else 120,scrub_git=scrub,start_timeout=420,max_start_attempts=5,
            purpose=dict(stage=stage,slot=slot,experiment_prefix='p2c1b42-'+self.cfg['run_id']+'-'+uuid.uuid4().hex[:12]))

class Source(Backend):
    def __init__(self,ctx,project,folder):
        self.ctx,self.job,self.folder=ctx,project,folder
        self.sessions={}
        self.train,self.val=tuple(TRAIN),tuple(VAL)
        self.events=[]
        self.error=None
        folder.mkdir(parents=True)
    def executor_tool(self,episode,name,args):
        if name=='task_close' and not args:
            s=self.sessions[episode['task_session']]
            s.ready=False
            return True
        return super().executor_tool(episode,name,args)
    def batch(self,cases,h,execute):
        assert list(cases) in (TRAIN,VAL)
        with ThreadPoolExecutor(5) as pool:
            results=list(pool.map(lambda k:execute('swe',k,h),cases))
        assert len(results)==5 and all(r['completed'] for r in results)
        return results
    def probe(self,name,args,harness,execute):
        if name=='validation_aggregate':return metric_rows(self.batch(VAL,harness,execute))
        return super().probe(name,args,harness,execute)
    def execute(self,domain,item,harness,actor):
        from verse.runtime import swe_judge as judge
        c=self.ctx
        c.broker.check()
        assert domain=='swe' and item in TRAIN+VAL and not audit_harness(harness)
        with c.lock:
            index=c.serial
            c.serial+=1
        name=f's{index:03d}'
        spec=c.cfg['grades'][name]
        folder=self.folder/name
        folder.mkdir()
        record=c.records[item]
        instance=judge._as_instance(record)
        problem=instance.get('problem_statement') or record.get('problem_statement')
        assert problem and instance['base_commit']==record['base_commit']
        key=uuid.uuid4().hex
        env=c.session(item,'solver',index,True)
        self.sessions[key]=env
        row=dict(case=item,slot=name)
        try:
            try:
                env.start()
                c.broker.check()
                c.broker.local.session=env
                answer=actor(dict(domain='swe',_host_episode_id=name,task_session=key,wall_seconds=3300,
                                  public_instance=dict(problem_statement=problem,bound_image=env.image)))
                assert answer['status']=='completed' and isinstance(answer['patch'],str)
                if any(s.get('kind')=='spam_abort' for s in answer['steps']):raise RuntimeError('Native protocol abort')
                c.broker.check()
            finally:
                self.sessions.pop(key,None)
                row['solver_attempts']=env.startup_attempts
                row['solver_isolation']=getattr(env,'isolation',None)
                row['solver_head']=getattr(env,'actual',None)
                env.close()
            grader=c.session(item,'grader',index,False)
            try:
                grade(grader,instance,answer['patch'],judge,folder,name,
                      lambda k,data:upload_checkpoint(spec,data),row)
            finally:
                row['grader_attempts']=grader.startup_attempts
                row['grader_isolation']=getattr(grader,'isolation',None)
            assert row['cleanup']=='verified' and c.api.created[grader.experiment]!=c.api.created[env.experiment]
            self.events.append(row)
            return dict(task_id=item,completed=True,agent_trace=answer['transcript'],agent_patch=answer['patch'],
                        normal_completion=answer['turns']<100,passed=row['passed'])
        except BaseException as e:
            row['error']=self.error=type(e).__name__
            c.broker.failed.set()
            raise
        finally:
            write(folder/'decision.json',row)
