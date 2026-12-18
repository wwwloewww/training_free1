"""All private scoring stays here. Expose only agent traces on train, scalars on shared validation."""
import threading,time,uuid,shutil
from concurrent.futures import ThreadPoolExecutor
from contract import *
from trace_view import compact_trace,patch_view,wire
from durable import grade
from loop_guard import LOOP_END
from checkpoints import grade_ack
from rock_session import ROCKContainerSession
from phase2b_rev8_resume.experiment_backend import Backend,metric_rows
from phase2b_rev8_resume.rev12_coordinator import audit_harness
from rock_api import RockAPI

import traceback,re
from rock_api import ReadFailure
API=RockAPI


def failure_record(folder,slot,tool,env,error):
    # Never serialize the exception message, source lines, locals or tool arguments.
    allowed={'task_execute','task_get_patch','task_start','task_close','official_grade'}
    stages={'startup','lifecycle','head','ownership','git_baseline','isolation','ready','command_once',
            'sha256_stdout','sha256_stderr','base64_stdout','base64_stderr','verify_stdout',
            'verify_stderr','complete','grader_input_hash','initial'}
    step=getattr(env,'step',None)
    reason='tool_failure'
    if isinstance(error,PermissionError):reason='access_denied'
    if isinstance(error,ReadFailure) and re.fullmatch(
            r'http_[0-9]{3}|transport_or_json|application_error|response_schema|metadata_schema|invalid_response|invalid_base64|short_block',str(error)):
        reason=str(error)
    if str(error)=='ROCK HTTP 429':reason='http_429'
    if str(error)=='ROCK command log hash mismatch':reason='hash_mismatch'
    frame_list=[]
    for f in traceback.extract_tb(error.__traceback__)[-10:]:
        if Path(f.filename).name in ('backend.py','experiment_backend.py','rock_api.py','rock_session.py','durable.py'):
            frame_list.append(dict(file=Path(f.filename).name,line=f.lineno,function=f.name))
    record=dict(slot=slot,tool_name=tool if tool in allowed else 'unknown',
                step=step if step in stages else 'unknown',error_type=type(error).__name__,
                reason=reason,frames=frame_list)
    fields=getattr(getattr(env.api,'diagnostic',None),'fields',{})
    if isinstance(fields,dict):
        for k,pattern in [('http','[1-5][0-9]{2}'),('business_code','[0-9]{1,8}'),('request_id_sha256','[0-9a-f]{64}')]:
            if re.fullmatch(pattern,str(fields.get(k,''))):record[k]=fields[k]
    target=folder/'tool_failure.json'
    if not target.exists():write(target,record)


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
            except RuntimeError as error:
                if i==2 or isinstance(error,ReadFailure) or '429' in str(error):raise
                if exp in api.submitted:api.close_experiment(exp)
    return 0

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
        self.views=ctx.__dict__.setdefault('all_views',[])
        self.events=[]
        self.kind='probe'
        self.error=None
        folder.mkdir(parents=True)
    def view(self,trace,channel,limit=49152):
        result=compact_trace(trace,max_total_bytes=limit)
        stats={k:v for k,v in result.items() if k!='steps'}
        with self.ctx.lock:
            self.views.append(dict(stats,channel=channel))
            write(self.ctx.out/'view_stats.json',self.views)
        return result
    def initial_evidence(self,firewall,traces,role):
        return [dict(task_id=r['task_id'],trace=self.view(r['trace'],role))
                for r in firewall.training_evidence(traces)]
    def training_feedback(self,name,item,value):
        original=super().training_feedback(name,item,value)
        patch=patch_view(original['agent_patch'])
        result=dict(completed=True,agent_trace=None,agent_patch=patch)
        result['agent_trace']=self.view(original['agent_trace'],name,49152-len(wire(result))+4)
        assert len(wire(result))<=49152
        return result
    def executor_tool(self,episode,name,args):
        s=self.sessions[episode['task_session']]
        try:
            if name=='task_close' and not args:
                s.ready=False
                return True
            return super().executor_tool(episode,name,args)
        except Exception as error:
            slot=f"s{s.purpose['slot']:03d}"
            failure_record(self.folder/slot,slot,name,s,error)
            raise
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
        row=dict(case=item,slot=name,purpose=self.kind)
        try:
            try:
                env.start()
                c.broker.check()
                c.broker.local.session=env
                answer=actor(dict(domain='swe',_host_episode_id=name,task_session=key,wall_seconds=3300,
                                  public_instance=dict(problem_statement=problem,bound_image=env.image)))
                assert answer['status']=='completed' and isinstance(answer['patch'],str)
                last=answer['steps'][-1] if answer['steps'] else {}
                hit=last.get('kind')=='repetitive_tool_loop_cap'
                if hit:
                    assert answer['transcript'][-1]['content']==LOOP_END
                    row['loop_cap']={k:last[k] for k in ('kind','consecutive','total')}
                row['normal_completion']=not hit and answer['turns']<100 and not any(
                    m.get('content')=='(episode wall-clock cap hit)' for m in answer['transcript'])
                if any(s.get('kind')=='spam_abort' for s in answer['steps']):raise RuntimeError('Native protocol abort')
                c.broker.check()
            finally:
                self.sessions.pop(key,None)
                if isinstance(getattr(env,'read_retries',None),list):row['solver_read_retries']=env.read_retries
                row['solver_attempts']=env.startup_attempts
                row['solver_isolation']=getattr(env,'isolation',None)
                row['solver_head']=getattr(env,'actual',None)
                env.close()
            grader=c.session(item,'grader',index,False)
            try:
                grade(grader,instance,answer['patch'],judge,folder,name,
                      lambda k,data:grade_ack(spec,data),row)
            except Exception as error:
                failure_record(folder,name,'official_grade',grader,error)
                raise
            finally:
                if isinstance(getattr(grader,'read_retries',None),list):row['grader_read_retries']=grader.read_retries
                row['grader_attempts']=grader.startup_attempts
                row['grader_isolation']=getattr(grader,'isolation',None)
            assert row['cleanup']=='verified' and c.api.created[grader.experiment]!=c.api.created[env.experiment]
            self.events.append(row)
            return dict(task_id=item,completed=True,agent_trace=answer['transcript'],agent_patch=answer['patch'],
                        normal_completion=row['normal_completion'],passed=row['passed'])
        except BaseException as e:
            row['error']=self.error=type(e).__name__
            c.broker.failed.set()
            raise
        finally:
            write(folder/'decision.json',row)
