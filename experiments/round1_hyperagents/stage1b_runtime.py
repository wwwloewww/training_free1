"""Trusted CPU operations, one-item sandboxes, and immutable paper-only grading."""
from concurrent.futures import ThreadPoolExecutor,as_completed
import csv
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import threading
import stat
if __package__:
    from .stage1b_rpc import start
    from . import firewall
else:
    from stage1b_rpc import start
    import firewall

QUESTION_WALL_SECONDS=6000
ACCOUNTING_DRAIN_SECONDS=4800


def read(path):return json.loads(Path(path).read_text())
def write(path,value):Path(path).write_text(json.dumps(value,indent=2))


def output_guard(directory,limit=64*1024**2):
    """Never let a host reader or archive follow actor-created special paths."""
    violations=[];total=0;count=0
    for path in directory.rglob('*'):
        count+=1;mode=path.lstat().st_mode
        if stat.S_ISDIR(mode):continue
        if not stat.S_ISREG(mode):
            violations.append(path.relative_to(directory).as_posix());path.unlink();continue
        total+=path.stat().st_size
        if count>5000 or total>limit:
            violations.append('output_resource_limit');shutil.rmtree(directory);directory.mkdir();break
    return violations


class Runtime:
    def __init__(self,root,out,config,rpc):
        self.root=Path(root);self.out=Path(out);self.config=config;self.rpc=rpc
        self.uid=config['actor_uid'];self.name=config['name']
        os.environ['CONTAINERS_CONF']=str(self.root/'containers-stage1a.conf')
        spec=importlib.util.spec_from_file_location('frozen_paper_'+self.name,self.root/'evaluator/domains/paper_review/utils.py')
        self.formatter=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.formatter)
        csv.field_size_limit(32*1024**2)
        self.rows={s:list(csv.DictReader((self.root/'data/paper_review'/('source_'+s+'.csv')).open(newline='')))
                   for s in ('train','val')}
        assert all(len(v)==50 for v in self.rows.values())
        assert not {r['question_id'] for r in self.rows['train']} & {r['question_id'] for r in self.rows['val']}
        manifest=read(self.root/'source-manifest.json')
        self.evaluator_hashes={p:h for p,h in manifest['files'].items() if p.startswith('evaluator/')}

    def engine(self):
        result=['podman','--storage-driver=vfs','--runtime=crun']
        if os.environ.get('TRAININGFREE_ENGINE_USERNS')=='1':
            result=[sys.executable,str(self.root/'userns_exec.py')]+result
        return result

    def container(self,name,mounts,command,timeout=120,env=None,cwd='/',uid=None):
        name='tf1b-'+self.name+'-'+name
        argv=self.engine()+['run','--rm','--name',name,'--network=none','--http-proxy=false',
            '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--cgroups=disabled',
            '--tmpfs','/tmp:rw,nosuid,size=256m','--user',str(self.uid if uid is None else uid),'--workdir',cwd]
        for src,dest,mode in mounts:argv+=['-v',str(Path(src).resolve())+':'+dest+':'+mode]
        options={'OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','TOKENIZERS_PARALLELISM':'false',**(env or {})}
        for key,value in options.items():argv+=['-e',key+'='+str(value)]
        argv+=['-v',str(self.root/'runtime/sandbox_limits.py')+':/sandbox_limits.py:ro']
        argv+=['trainingfree1-stage1a-cpu','python','/sandbox_limits.py']+command
        began=time.monotonic()
        proc=None;cleanup_attempted=False;cleanup_error=None
        def cleanup():
            nonlocal cleanup_attempted,cleanup_error
            cleanup_attempted=True
            try:
                result=subprocess.run(self.engine()+['rm','-f',name],cwd=self.root,capture_output=True,timeout=180)
                if result.returncode:cleanup_error='container_cleanup_nonzero'
            except subprocess.TimeoutExpired:cleanup_error='container_cleanup_timeout'
        try:
            proc=subprocess.Popen(argv,cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            tails={};excess=threading.Event()
            def drain(stream,key):
                buf=b'';total=0
                while True:
                    block=stream.read(8192)
                    if not block:break
                    total+=len(block);buf=(buf+block)[-8192:]
                    if total>16*1024**2:excess.set()
                tails[key]=buf.decode(errors='replace')[-3000:]
            threads=[threading.Thread(target=drain,args=(proc.stdout,'stdout'),daemon=True),
                     threading.Thread(target=drain,args=(proc.stderr,'stderr'),daemon=True)]
            for thread in threads:thread.start()
            error=None
            while proc.poll() is None:
                if time.monotonic()-began>timeout:error='actor_wall_timeout';break
                if excess.is_set():error='actor_stdout_limit_exceeded';break
                time.sleep(.2)
            if error:
                cleanup()
                try:proc.wait(timeout=30)
                except subprocess.TimeoutExpired:proc.kill();proc.wait()
            for thread in threads:thread.join(timeout=3)
            if excess.is_set() and error is None:error='actor_stdout_limit_exceeded'
            return {'exit_code':proc.returncode,'error':error,'cleanup_error':cleanup_error,
                    **tails,'wall_seconds':round(time.monotonic()-began,3)}
        finally:
            # podman run --rm already removed normal completed containers.
            # Concurrent redundant rm caused lock timeouts and masked outputs.
            if proc is not None and proc.poll() is None and not cleanup_attempted:cleanup()

    def env(self):
        return {'OPENAI_BASE_URL':'http://127.0.0.1:8080/v1','OPENAI_API_BASE':'http://127.0.0.1:8080/v1',
                'OPENAI_API_KEY':'ledger-proxy-only','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
                'TOKENIZERS_PARALLELISM':'false','PYTHONHASHSEED':self.config['seed'],
                'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'}

    def question(self,source,row,generation,split,case):
        ident=row['question_id'];key=hashlib.sha256(ident.encode()).hexdigest()[:20]
        folder=case/'items'/key;folder.mkdir(parents=True)
        output=folder/'output';output.mkdir();os.chown(output,self.uid,self.uid)
        input_dir=folder/'input';input_dir.mkdir()
        item={'id':ident,'inputs':self.formatter.format_input_dict(row)}
        write(input_dir/'item.json',{'item':item,'source_hashes':firewall.hashes(firewall.snapshot(source))})
        context={'generation_id':generation,'split':split,'question_id':ident}
        prior=(self.config.get('prior_failed_accounting') or {}).get(ident,[]) if generation==self.config.get('replay_generation',0) and split in ('train','val','screen') else []
        assert len(prior)<=8
        gateway=start(self.rpc,folder/'proxy','solver_task',self.config['run_id']+f'-g{generation}-{split}',
                      context,'solver_qwen',8-len(prior),prior_accounting=prior)
        execution=None
        try:
            if self.rpc.exhausted.is_set() or self.rpc.failed.is_set():
                result={'id':ident,'prediction':None,'status':'seed_stopped_before_question'}
            else:
                execution=self.container(f'g{generation}-{split}-{key}',[
                    (source,'/initial','ro'),(input_dir,'/input','ro'),(output,'/output','rw'),
                    (folder/'proxy','/proxy','ro'),(self.root/'actor_runtime','/runner','ro')],
                    ['python','/runner/question_runner.py'],timeout=QUESTION_WALL_SECONDS,env=self.env(),cwd='/initial')
                violations=output_guard(output)
                path=output/'result.json'
                try:
                    result=read(path) if not violations and path.is_file() and path.stat().st_size<=1024**2 else None
                    assert isinstance(result,dict) and result['id']==ident and 'prediction' in result
                except (ValueError,AssertionError,KeyError):
                    result={'id':ident,'prediction':None,'status':'actor_protocol_error'}
                if execution.get('cleanup_error'):
                    result.update(prediction=None,status='infrastructure_error');self.rpc.failed.set()
                elif execution.get('error'):result.update(prediction=None,status=execution['error'])
                elif execution.get('exit_code')!=0:result.update(prediction=None,status='actor_process_error')
                if violations:result.update(prediction=None,status='actor_output_path_violation',output_violations=violations)
        finally:
            gateway.shutdown()
            drained=gateway.wait_idle(ACCOUNTING_DRAIN_SECONDS)
            stats=gateway.snapshot();gateway.server_close()
        if not drained or stats['transport_errors'] or stats['unknown_usage_requests']:
            result.update(prediction=None,status='infrastructure_error');self.rpc.failed.set()
        elif stats['blocked_requests']:
            result.update(prediction=None,status='actor_llm_call_limit_exceeded')
        elif stats['policy_rejections']:
            result.update(prediction=None,status='actor_request_policy_error')
        result['usage']=stats
        replay=(self.config.get('replay_by_question') or {}).get(ident) if generation==self.config.get('replay_generation',0) and split in ('train','val','screen') else None
        if replay and replay.get('has_original_prediction') and result.get('status')=='completed':
            if result.get('prediction')!=replay['original_prediction']:
                result.update(prediction=None,status='infrastructure_error');self.rpc.failed.set()
        result['valid_label']=isinstance(result.get('prediction'),str) and result['prediction'] in ('accept','reject')
        write(folder/'execution.json',execution);write(folder/'result.json',result)
        return result

    def grade(self,rows,predictions,case):
        for name,expected in self.evaluator_hashes.items():
            assert hashlib.sha256((self.root/name).read_bytes()).hexdigest()==expected
        dest=case/'grading';dest.mkdir();dest.chmod(0o777);by_id={r['id']:r for r in predictions}
        with (dest/'predictions.csv').open('w',newline='') as file:
            writer=csv.DictWriter(file,fieldnames=list(rows[0])+['prediction']);writer.writeheader()
            for row in rows:
                value=by_id[row['question_id']]['prediction']
                writer.writerow({**row,'prediction':'None' if value is None else value})
        execution=self.container('grade-'+hashlib.sha256(str(case).encode()).hexdigest()[:14],
            [(self.root/'evaluator','/evaluator','ro'),(dest,'/evals','rw')],
            ['python','-m','domains.report','--domain','paper_review','--dname','/evals'],cwd='/evaluator',uid=0)
        if execution['exit_code']!=0:raise RuntimeError('Frozen paper evaluator failed')
        report=read(dest/'report.json');assert report['total']==len(rows)
        return report

    def reuse_completed_case(self,source,rows,generation,split,tag,previous):
        if not (previous/'summary.json').exists():return None
        assert 0<=generation<=15 and split in ('train','val','screen')
        context=read(previous/'context.json');ids=[r['question_id'] for r in rows]
        assert context=={'generation_id':generation,'split':split,'question_ids':ids}
        expected=firewall.hashes(firewall.snapshot(source))
        for row in rows:
            key=hashlib.sha256(row['question_id'].encode()).hexdigest()[:20]
            item=read(previous/'items'/key/'input/item.json')
            assert item['source_hashes']==expected,'Completed answers belong to a different source tree'
            assert item['item']=={'id':row['question_id'],'inputs':self.formatter.format_input_dict(row)}
        predictions=read(previous/'predictions.json');summary=read(previous/'summary.json')
        assert [r['id'] for r in predictions]==ids and summary['n']==len(ids)
        assert all(r['status'] not in ('infrastructure_error','seed_stopped_before_question') for r in predictions)
        shutil.copytree(previous,self.out/'evaluations'/tag)
        return summary,predictions

    def evaluate(self,source,rows,generation,split,tag,previous=None):
        case=self.out/'evaluations'/tag;case.mkdir(parents=True)
        write(case/'context.json',{'generation_id':generation,'split':split,'question_ids':[r['question_id'] for r in rows]})
        predictions=[];reuse_ids=[]
        if previous is not None and previous.exists():
            assert read(previous/'context.json')==read(case/'context.json')
            expected=firewall.hashes(firewall.snapshot(source))
            for row in rows:
                key=hashlib.sha256(row['question_id'].encode()).hexdigest()[:20];folder=previous/'items'/key
                if not (folder/'result.json').exists():continue
                result=read(folder/'result.json')
                if result['status'] in ('infrastructure_error','seed_stopped_before_question'):continue
                item=read(folder/'input/item.json')
                assert item['source_hashes']==expected and item['item']=={'id':row['question_id'],'inputs':self.formatter.format_input_dict(row)}
                assert result['id']==row['question_id'] and result['usage']['provider_requests']<=8
                shutil.copytree(folder,case/'items'/key);predictions.append(result);reuse_ids.append(row['question_id'])
            write(case/'reused_results.json',{'ids':reuse_ids,'source_hashes':expected,'new_model_calls_for_reused_items':0})
        with ThreadPoolExecutor(max_workers=self.config.get('question_concurrency',8)) as pool:
            futures=[pool.submit(self.question,source,row,generation,split,case) for row in rows if row['question_id'] not in reuse_ids]
            for future in as_completed(futures):predictions.append(future.result())
        predictions=sorted(predictions,key=lambda p:next(i for i,r in enumerate(rows) if r['question_id']==p['id']))
        write(case/'predictions.json',predictions)
        if self.rpc.exhausted.is_set():raise BudgetStop('hard_token_budget_exhausted')
        if self.rpc.failed.is_set() or any(p['status'] in ('infrastructure_error','seed_stopped_before_question') for p in predictions):
            raise RuntimeError('Seed infrastructure incomplete; do not score missing answers as model errors')
        report=self.grade(rows,predictions,case)
        n=len(rows);calls=sum(p['usage']['provider_requests'] for p in predictions)
        tokens=sum(p['usage']['confirmed_tokens'] for p in predictions)
        legacy_unknown=sum(p['usage'].get('prior_unknown_usage_requests',0) for p in predictions)
        legacy_reserved=sum(p['usage'].get('prior_unknown_reserved_tokens',0) for p in predictions)
        summary={'n':n,'accuracy':report['overall_accuracy'],'correct':report['total_correct'],
            'valid_label_rate':sum(p['valid_label'] for p in predictions)/n,
            'mean_solver_calls_per_task':calls/n,'mean_solver_tokens_per_task':None if legacy_unknown else tokens/n,
            'mean_solver_known_tokens_per_task':tokens/n,'unknown_solver_requests':legacy_unknown,
            'unknown_solver_reserved_tokens':legacy_reserved,
            'solver_calls':calls,'solver_tokens':tokens,'case':case.relative_to(self.out).as_posix()}
        write(case/'summary.json',summary);return summary,predictions

    def publish_history(self,node,train,train_predictions,val,history,source_rows):
        assert {r['question_id'] for r in source_rows}<={r['question_id'] for r in self.rows['train']}
        folder=history/node;folder.mkdir(exist_ok=True)
        scalar_keys={'n','accuracy','correct','valid_label_rate','mean_solver_calls_per_task','mean_solver_tokens_per_task',
                     'mean_solver_known_tokens_per_task','unknown_solver_requests','unknown_solver_reserved_tokens'}
        for split,summary in (('train',train),('val',val)):
            write(folder/(split+'_summary.json'),{k:v for k,v in summary.items() if k in scalar_keys})
        indexed={r['question_id']:r for r in source_rows};failed=[];trace_dir=folder/'train_failure_traces';trace_dir.mkdir(exist_ok=True)
        for prediction in train_predictions:
            row=indexed[prediction['id']];value=prediction.get('prediction')
            if not isinstance(value,str) or value.strip().lower()!=row['outcome'].strip().lower():
                failed.append({'id':prediction['id'],'inputs':self.formatter.format_input_dict(row),
                               'prediction':value,'ground_truth':row['outcome']})
                key=hashlib.sha256(prediction['id'].encode()).hexdigest()[:20]
                for case in (self.out/'evaluations').glob('*'):
                    # Only look in the recorded training cases, never val paths.
                    if case.name not in train.get('source_cases',[Path(train['case']).name]):continue
                    assert read(case/'context.json')['split'] in ('train','screen')
                    trace=case/'items'/key/'output/trace.md'
                    if trace.exists():shutil.copyfile(trace,trace_dir/(key+'.md'))
        write(folder/'train_failures.json',failed)


class BudgetStop(RuntimeError):pass
