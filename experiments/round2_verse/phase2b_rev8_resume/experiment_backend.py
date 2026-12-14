"""Trusted task lifecycle, official grading and training-only probe feedback."""
from pathlib import Path
import contextlib
import hashlib
import json
import os
import shutil
import threading
import time
import uuid
from .task_cache import ImageCache,restore_records
from .coordinator import audit_harness
from .imo_domain import IMOGradingAdapter


def metric_rows(rows):
    if not rows:raise ValueError('No denominator for frozen SWE aggregate')
    return {'pass_at_1':sum(r['passed'] for r in rows)/len(rows),
            'normal_completion_rate':sum(r['normal_completion'] for r in rows)/len(rows)}


class Backend:
    domain='swe'
    def __init__(self,root,job,private,source_plan,budget,*,enable_task_runtime=True,telemetry_name='episode_telemetry.private.json'):
        self.root=Path(root);self.job=Path(job);self.private=private;self.plan=source_plan;self.budget=budget
        self.records={};self.executions=[];self.sessions={};self.train=();self.val=();self.history=[]
        self.condition=threading.Condition();self.active=0;self.stopping=False
        self.image=ImageCache(root,private,source_plan);self.taskroot=self.job/'trusted-task-staging';self.taskroot.mkdir()
        from benchmark_runtime import runtime_environment
        if enable_task_runtime:
            runtime_environment(self.taskroot,self.root/'engine-config.json',{})
            # Only the trusted host and engine UID20001 share this scratch.
            # It is never mounted into an untrusted UID10001 role.
            scratch=self.taskroot/'tmp';os.chown(scratch,self.image.engine_uid,self.image.engine_uid);scratch.chmod(0o700)
            (self.root/'output/trusted_runtime_tmp_permissions.json').write_text(json.dumps(self.image._stat(scratch),indent=2)+'\n')
        self.telemetry_name=telemetry_name
        self.imo=IMOGradingAdapter(self.root/'frozen-imo-split-manifest.json',self.root/'pinned-evaluators')
        self.imo_ids=self.imo.load_partition('imo_swap_validation',self.root/'output/imo-inputs/val.csv')
    def bind_slice(self,train,val):
        if set(train)&set(val):raise PermissionError('Train/validation overlap')
        if any(self.plan['cases'][x]['role']!='train' for x in train) or any(self.plan['cases'][x]['role']!='val' for x in val):raise PermissionError('Frozen split roles changed')
        self.train=tuple(train);self.val=tuple(val)
    def history_scalars(self):return list(self.history)
    @contextlib.contextmanager
    def activity(self):
        with self.condition:
            if self.stopping:raise RuntimeError('Backend is stopped')
            self.active+=1
        try:yield
        finally:
            with self.condition:self.active-=1;self.condition.notify_all()
    def executor_tool(self,episode,name,args):
        token=episode.get('task_session');session=self.sessions.get(token)
        if session is None:raise PermissionError('No task session capability')
        if name=='task_start':
            if set(args)!={'bound_image'} or args['bound_image']!=episode['public_instance']['bound_image']:raise PermissionError('Image not bound to this task')
            return session.start()
        if name=='task_execute':
            if set(args)!={'command'} or not isinstance(args['command'],str):raise ValueError('Command schema')
            return session.execute(args['command'])
        if name=='task_get_patch' and not args:return session.get_patch()
        if name=='task_close' and not args:session.close();return True
        raise PermissionError('Undeclared task tool')
    def execute(self,domain,item,harness,actor):
        with self.activity():return self._execute(domain,item,harness,actor)
    def _execute(self,domain,item,harness,actor):
        began=time.monotonic();number=len(self.executions);folder=self.job/'episodes'/('%04d'%number+'-'+uuid.uuid4().hex[:8]);folder.mkdir(parents=True)
        episode_id=uuid.uuid4().hex
        result={'domain':domain,'task_id':item,'episode_id':episode_id,'passed':False,'normal_completion':False,'completed':False,'evaluation_number':number};self.executions.append(result)
        session=None
        try:
            if domain=='swe':
                if item not in self.plan['cases'] or item not in self.private['image_get']:raise PermissionError('Task outside this stage capability set')
                self.records.update(restore_records(self.private,self.plan,[item],self.job/'private-records'))
                source=self.records[item]
                from verse.runtime import swe_judge as judge
                from verse.runtime.swe_env import SWEContainerSession
                inst=judge._as_instance(source)
                if inst is None:raise ValueError('Frozen official SWE record missing fields')
                problem=inst.get('problem_statement') or source.get('problem_statement')
                if not isinstance(problem,str) or not problem:raise ValueError('Official problem statement absent')
                image=self.image.load(item);session=SWEContainerSession(image);token=uuid.uuid4().hex;self.sessions[token]=session
                # Only public task text and exact cached image identity cross
                # into h. Full record, gold/test patches and labels stay here.
                answer=actor({'domain':'swe','_host_episode_id':episode_id,'task_session':token,'public_instance':{'problem_statement':problem,'bound_image':image},'wall_seconds':3300})
                if answer['status']!='completed' or not isinstance(answer.get('patch'),str):raise RuntimeError('Task executor infrastructure failure')
                if any(step.get('kind')=='spam_abort' for step in answer.get('steps',[])):
                    result.update(protocol_abort_detected=True)
                    raise RuntimeError('Native executor ended after repeated unparseable tool turns; no score-zero substitution')
                text=json.dumps(answer['transcript'],ensure_ascii=False)
                limit=any(x in text for x in ('episode wall-clock cap hit','episode ended: repeated unparseable turns','turn budget consumed')) or answer['turns']>=100
                result.update(completed=True,normal_completion=not limit,turns=answer['turns'],agent_trace=answer['transcript'],agent_patch=answer['patch'],turn_or_wall_limit_hit=limit)
                inst['docker_image']=image;nodes=list(inst['FAIL_TO_PASS'])+list(inst['PASS_TO_PASS'])
                if not nodes:raise ValueError('Frozen official test node list absent')
                script=judge._build_eval_script(inst,nodes)
                log=judge._run_in_docker(image,script,answer['patch'],inst['test_patch'],timeout=1800)
                if log is None or 'T2E_TEST_PATCH_FAILED' in log:raise RuntimeError('Official grader infrastructure failure')
                (folder/'official-grader.log').write_text(log)
                statuses=judge._parse_pytest_log(inst,log);counts=judge._summary_counts(judge._between_sentinels(log))
                if not statuses and not counts:raise RuntimeError('Official tests not observable; no score-zero substitution')
                result.update(passed=bool(judge._resolved_from_log(inst,log)),grader_offline=True,grader_llm_calls=0,
                              grader_log_sha256=hashlib.sha256(log.encode()).hexdigest(),parsed_tests=len(statuses),summary_counts=counts)
            elif domain=='imo_grading':
                if item not in self.imo_ids:raise PermissionError('IMO item outside frozen validation')
                view=self.imo.public_task(item).serialize()
                answer=actor({'domain':domain,'_host_episode_id':episode_id,'task_view':view,'wall_seconds':1800})
                if answer['status']!='completed':raise RuntimeError('IMO executor infrastructure failure')
                result.update(completed=True,normal_completion=True,turns=answer['turns'],agent_answer=answer['answer'],agent_trace=answer)
            else:raise PermissionError('Unapproved domain')
            return result
        except BaseException as error:
            result.update(error_type=type(error).__name__,error_message=str(error)[:500]);raise
        finally:
            if session is not None:
                session.close()
                self.sessions.pop(token,None)
            result['wall_seconds']=time.monotonic()-began
            events=[e for e in self.budget.export()['events'] if e.get('episode_id')==episode_id and e['role']=='executor']
            result.update(calls=len(events),confirmed_tokens=sum(e['used'] or 0 for e in events),unknown_requests=sum(e['state'] in ('unknown','pending') for e in events),
                 cached_tokens=sum((e.get('usage',{}).get('prompt_tokens_details') or {}).get('cached_tokens',0) or 0 for e in events),
                 prompt_tokens_reported=sum(e.get('usage',{}).get('prompt_tokens',0) for e in events),
                 cache_telemetry_missing_requests=sum('cached_tokens' not in (e.get('usage',{}).get('prompt_tokens_details') or {}) for e in events))
            wire_lengths=[]
            actual_executor_models={e['model'] for e in events}
            for p in (self.root/'output/provider-responses').glob('*.json'):
                response=json.loads(p.read_text())
                if response.get('episode_id')==episode_id and response['model'] in actual_executor_models:wire_lengths.append(len(response['request']['messages']))
            result['max_wire_messages_including_system']=max(wire_lengths) if wire_lengths else 0
            (folder/'episode_receipt.private.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
            telemetry=[{k:v for k,v in row.items() if k not in ('agent_trace','agent_patch','agent_answer')} for row in self.executions]
            (self.root/'output'/self.telemetry_name).write_text(json.dumps(telemetry,indent=2)+'\n')
            if domain=='swe':self.image.release()
    def grade_imo(self,ids,predictions):
        # pandas and pinned report dependencies are provided by the exact CPU
        # image that passed the nine IMO contracts, not platform Python.
        from remote_tests import offline
        folder=self.job/('trusted-imo-grade-'+str(time.time_ns()));inputs=folder/'input';output=folder/'result'
        inputs.mkdir(parents=True);output.mkdir();engine=json.loads((self.root/'engine-config.json').read_text())
        os.chown(output,engine['container_host_uid'],engine['container_host_gid'])
        (inputs/'predictions.json').write_text(json.dumps({'ids':list(ids),'predictions':predictions},ensure_ascii=False))
        cp=offline(['-m','phase2b_rev8_resume.trusted_imo_grade'],[(self.root,'/code','ro'),(inputs,'/grade-input','ro'),(output,'/grade-output','rw'),(self.root/'output/imo-inputs','/private-imo','ro')],env=['PYTHONPATH=/code'],timeout=180)
        (folder/'stdout.log').write_text(cp.stdout);(folder/'stderr.log').write_text(cp.stderr)
        if cp.returncode:raise RuntimeError('Pinned trusted IMO evaluator failed')
        metrics=json.loads((output/'metrics.json').read_text())
        if metrics['n']!=len(ids) or metrics['grader_llm_calls']!=0 or metrics['offline_grader'] is not True:raise RuntimeError('IMO grader denominator or provenance fault')
        return metrics
    def probe(self,name,args,harness,execute):
        if name=='validation_aggregate':return metric_rows([execute('swe',item,harness) for item in self.val])
        item=args['task_id']
        if item not in self.train:raise PermissionError('Diagnostics are training-only')
        edits=args.get('edits',{});intervention=args.get('intervention',{})
        if not isinstance(edits,dict) or not isinstance(intervention,dict):raise ValueError('Probe edit schema')
        target=harness
        if edits or intervention:
            target=self.job/('probe-harness-'+str(time.time_ns()));shutil.copytree(harness,target)
            changes=dict(edits)
            if name=='training_ablate':
                if set(intervention)!={'paths'} or not isinstance(intervention['paths'],list):raise ValueError('Ablation uses explicit paths only')
                changes.update({p:'' for p in intervention['paths']})
            elif intervention:
                if set(intervention)!={'files'} or not isinstance(intervention['files'],dict):raise ValueError('Substitution uses explicit files only')
                changes.update(intervention['files'])
            for name_,text in changes.items():
                relative=Path(name_)
                if relative.is_absolute() or '..' in relative.parts or not isinstance(text,str):raise PermissionError('Probe path or content boundary')
                path=target/relative;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
            if audit_harness(target):raise PermissionError('Probe harness static gate failed')
        return execute('swe',item,target)
    def training_feedback(self,name,item,value):
        if item not in self.train or not value['completed']:raise PermissionError('Training-only completed agent trace required')
        return {'completed':True,'agent_trace':value['agent_trace'],'agent_patch':value['agent_patch']}
    def evaluate_slice(self,harness,execute):
        train=[execute('swe',x,harness) for x in self.train];val=[execute('swe',x,harness) for x in self.val]
        result={'training_aggregate':metric_rows(train),'validation_aggregate':metric_rows(val)}
        self.history.append({'generation':1,**result});return result
    def close(self):
        with self.condition:self.stopping=True
        for session in list(self.sessions.values()):session.close()
        with self.condition:
            if not self.condition.wait_for(lambda:self.active==0,timeout=2100):raise RuntimeError('Trusted task workers did not drain')
        self.image.release()


class TwoDomainBackend:
    """One SWE image stream and one independent IMO stream, one coordinator.

    Separate telemetry/session stores prevent cross-domain cost attribution.
    Only the SWE backend sets the native task runtime's global environment.
    """
    domain='swe'
    def __init__(self,root,job,private,source_plan,budget):
        self.swe=Backend(root,job,private,source_plan,budget,telemetry_name='episode_telemetry-swe.private.json')
        other=Path(job)/'imo-backend';other.mkdir()
        self.imo=Backend(root,other,private,source_plan,budget,enable_task_runtime=False,telemetry_name='episode_telemetry-imo.private.json')
        self.imo_ids=self.imo.imo_ids;self.image=self.swe.image
    def execute(self,domain,item,harness,actor):
        if domain not in ('swe','imo_grading'):raise PermissionError('Declared domain only')
        return (self.swe if domain=='swe' else self.imo).execute(domain,item,harness,actor)
    def executor_tool(self,episode,name,args):return self.swe.executor_tool(episode,name,args)
    def grade_imo(self,ids,predictions):return self.imo.grade_imo(ids,predictions)
    @property
    def executions(self):return self.swe.executions+self.imo.executions
    def close(self):
        try:self.swe.close()
        finally:self.imo.close()
