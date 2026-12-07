"""Stage1A only: two generations, five training and five validation examples."""
import ast
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import time

ASSET=Path(__file__).resolve().parent


def recover_baseline(ctx):
    """Retry only unfinished IDs after transport outages, at most two rounds.

    Completed answers are retained irrespective of score. Prompts, S0 and
    official scoring remain unchanged; every retry uses the original ledger.
    """
    import csv
    csv.field_size_limit(32 * 1024**2)
    original=json.loads((ctx['out']/'headroom.json').read_text())
    recovered=[]
    attempts=[]
    for old in original['cases']:
        if old['status']=='complete':
            recovered.append(old); continue
        alias,domain=old['alias'],old['domain']
        split='source_val' if domain=='paper_review' else 'val'
        formatter=ctx['formatter'](domain)
        with (ctx['root']/'data'/domain/(split+'.csv')).open(newline='') as f:
            rows=list(csv.DictReader(f))
        assert len(rows)==50
        old_case=ctx['out']/(domain+'-'+alias)
        path=old_case/'solver/predictions.json'
        previous=json.loads(path.read_text()) if path.exists() else []
        complete={p['id']:p for p in previous if p['status']=='completed'}
        previous_by_id={p['id']:p for p in previous}
        transport_errors={'APIConnectionError','APITimeoutError','Timeout','TimeoutError',
                          'InternalServerError','ServiceUnavailableError','RateLimitError',
                          'ConnectionError','ReadTimeout','RemoteDisconnected','APIError'}
        eligible={r[formatter.QUESTION_ID] for r in rows
                  if r[formatter.QUESTION_ID] not in previous_by_id or
                  previous_by_id[r[formatter.QUESTION_ID]].get('error_type') in transport_errors}
        for retry in (1,2):
            missing=[r for r in rows if r[formatter.QUESTION_ID] not in complete
                     and r[formatter.QUESTION_ID] in eligible]
            for batch in range(0,len(missing),2):
                selected=missing[batch:batch+2]
                items=[{'id':r[formatter.QUESTION_ID],'inputs':formatter.format_input_dict(r)} for r in selected]
                tag=f'recovery-{domain}-{alias}-{retry}-{batch}'
                execution,predictions,_=ctx['solve'](ctx['rpc'],alias,tag,items)
                completed=[p for p in predictions if p['status']=='completed']
                complete.update({p['id']:p for p in completed})
                attempts.append({'domain':domain,'alias':alias,'retry_round':retry,
                                 'requested_ids':[p['id'] for p in items],
                                 'completed_ids':[p['id'] for p in completed],
                                 'execution_exit_code':execution.get('exit_code')})
                if ctx['rpc'].exhausted.is_set():
                    raise RuntimeError('Hard budget exhausted during bounded transport recovery')
            if len(complete)==50: break
        blocked={p['id']:p.get('error_type') for p in previous
                 if p['status']!='completed' and p['id'] not in eligible}
        record={**old,'n_completed':len(complete),'recovery_attempts_bounded':2,
                'nontransport_errors_not_retried':blocked}
        if len(complete)==50:
            case=ctx['out']/('recovered-'+domain+'-'+alias)
            case.mkdir();(case/'solver').mkdir()
            predictions=[complete[r[formatter.QUESTION_ID]] for r in rows]
            (case/'solver/predictions.json').write_text(json.dumps(predictions))
            report=ctx['grade'](domain,rows,predictions,case)
            record.update(status='complete',accuracy=report['overall_accuracy'],
                          correct=report['total_correct'],n_scored=report['total'],
                          headroom_passed=0.35<=report['overall_accuracy']<=0.70,
                          artifact_subdir=case.name)
            if domain=='imo_grading':
                record.update(normalized_mae=report['normalized_mean_absolute_error'],
                              mae_points=report['normalized_mean_absolute_error']*7)
        recovered.append(record)
        (ctx['out']/'recovered_headroom.json').write_text(json.dumps(
            {'cases':recovered,'attempts':attempts,'completed_answers_replaced':False,
             'retry_selection':'unfinished IDs only, never accuracy'},indent=2))
    (ctx['out']/'recovered_headroom.json').write_text(json.dumps(
        {'cases':recovered,'attempts':attempts,'completed_answers_replaced':False,
         'retry_selection':'unfinished IDs only, never accuracy'},indent=2))
    return recovered


def load(name,filename):
    spec=importlib.util.spec_from_file_location(name,ASSET/filename)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(ctx):
    image_size=subprocess.run(ctx['engine']()+['image','inspect','--format','{{.Size}}',
        'trainingfree1-stage1a-cpu'],capture_output=True,text=True,timeout=30)
    assert image_size.returncode==0 and int(image_size.stdout.strip())>0
    starts=[]
    for repeat in range(3):
        began=time.monotonic()
        probe=ctx['container']('tf1-startup-'+str(repeat),[],['python','-c','pass'],timeout=30)
        assert probe.get('exit_code')==0,'CPU startup measurement failed'
        starts.append(round(time.monotonic()-began,3))
    (ctx['out']/'cpu_image_metrics.json').write_text(json.dumps({
        'image_size_bytes':int(image_size.stdout.strip()),'sequential_startup_seconds':starts,
        'startup_scope':'sandbox start, python exit and cleanup; no API calls',
        'gpu_requested':0},indent=2))
    if ctx['config'].get('revision') != 'Stage1A-Rev2':
        recover_baseline(ctx)
    guard=load('micro_guard','firewall.py')
    gateway=load('micro_gateway','rpc_gateway.py')
    watch_module=load('micro_watch','eval_access_watch.py')
    rpc,root,out=ctx['rpc'],ctx['root'],ctx['out']
    arm = ctx.get('coach_arm', 'I_0')
    generations = ctx.get('generations', 2)
    assert (arm, generations) in (('I_0', 2), ('I_0', 5), ('I_textbook', 2))
    micro=out/ctx.get('micro_folder', 'micro')
    micro.mkdir()
    history=micro/'eval_history'
    history.mkdir()
    manifest=json.loads((ASSET/'manifest.json').read_text())
    assert manifest['stage']=='1A' and manifest['generations']==generations and manifest['samples']==5
    initial=micro/'initial_code'
    shutil.copytree(root/'s0',initial)
    shutil.copyfile(ASSET/'official_meta_agent.py',initial/'meta_agent.py')
    assert hashlib.sha256((initial/'meta_agent.py').read_bytes()).hexdigest()==manifest['official_meta_sha256']
    formatter=ctx['formatter']('paper_review')
    import csv
    csv.field_size_limit(32 * 1024**2)
    rows={}
    for split in ('train','val'):
        with (root/'data/paper_review'/('source_'+split+'.csv')).open(newline='') as f:
            data=list(csv.DictReader(f))
        rows[split]=random.Random(42).sample(data,5)
    (micro/'split_ids.json').write_text(json.dumps({split:[r[formatter.QUESTION_ID] for r in data] for split,data in rows.items()},indent=2))
    env={**os.environ,'GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null',
         'GIT_CONFIG_NOSYSTEM':'1','GIT_TERMINAL_PROMPT':'0'}
    def git(args,cwd):
        return subprocess.run(['git','-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false',
            '-c','user.name=Stage1A','-c','user.email=stage1a@example.invalid']+args,
            cwd=cwd,env=env,capture_output=True,text=True,timeout=30)
    def commit(path):
        if not (path/'.git').exists(): assert git(['init'],path).returncode==0
        assert git(['add','--all'],path).returncode==0
        assert git(['commit','--allow-empty','-m','Stage1A frozen candidate'],path).returncode==0
    commit(initial)
    def items(split):
        return [{'id':r[formatter.QUESTION_ID],'inputs':formatter.format_input_dict(r)} for r in rows[split]]
    def evaluate(code,node):
        reports={}
        for split in ('train','val'):
            tag='micro-'+node+'-'+split
            case=out/tag
            if node=='initial':
                execution,predictions,case=ctx['solve'](rpc,'solver_qwen',tag,items(split))
            else:
                case.mkdir()
                inputs=case/'input'; inputs.mkdir()
                result_dir=case/'solver'; result_dir.mkdir(); result_dir.chmod(0o777)
                (inputs/'inputs.json').write_text(json.dumps({'alias':'solver_qwen','items':items(split),
                    'max_concurrency':ctx['config'].get('solver_threads_by_alias',{}).get('solver_qwen',4)}))
                snap=guard.snapshot(code)
                (inputs/'s0-manifest.json').write_text(json.dumps({'kind':'evolved_candidate','files_sha256':guard.hashes(snap)}))
                server=gateway.start(rpc,case/'proxy','solver_task',ctx['config']['run_id']+'-'+tag,'solver_qwen')
                try:
                    execution=ctx['container']('tf1-'+tag,[(code,'/initial','ro'),(inputs,'/input','ro'),
                        (result_dir,'/output','rw'),(case/'proxy','/proxy','ro'),
                        (root/'solver_runner.py','/runner.py','ro'),
                        (ASSET/'sdk_transport.py','/sdk_transport.py','ro')],['python','/runner.py'],timeout=5400,
                        env={'OPENAI_BASE_URL':'http://127.0.0.1:8080/v1','OPENAI_API_BASE':'http://127.0.0.1:8080/v1',
                             'OPENAI_API_KEY':'ledger-proxy-only','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
                             'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'},cwd='/initial')
                finally: server.shutdown()
                p=result_dir/'predictions.json'
                predictions=json.loads(p.read_text()) if p.exists() else []
            if execution.get('exit_code')!=0 or len(predictions)!=5 or any(p['status']!='completed' for p in predictions):
                raise RuntimeError('Micro evaluator infrastructure/runtime incomplete: '+tag)
            report=ctx['grade']('paper_review',rows[split],predictions,case)
            reports[split]=report['overall_accuracy']
            dest=history/node; dest.mkdir(exist_ok=True)
            (dest/(split+'_summary.json')).write_text(json.dumps({'accuracy':reports[split],'total':5}))
            if split=='train':
                predicted={p['id']:p['prediction'] for p in predictions}
                failed=[]
                for row in rows[split]:
                    ident=row[formatter.QUESTION_ID]
                    if str(predicted[ident]).strip().lower()!=row[formatter.GROUND_TRUTH_KEY].strip().lower():
                        failed.append({'id':ident,'inputs':formatter.format_input_dict(row),
                                       'prediction':predicted[ident],'ground_truth':row[formatter.GROUND_TRUTH_KEY]})
                (dest/'train_failures.json').write_text(json.dumps(failed))
                trace=dest/'train_failure_traces'; trace.mkdir()
                for item in failed:
                    filename=hashlib.sha256(item['id'].encode()).hexdigest()+'.md'
                    source=case/'solver/logs'/filename
                    if source.exists(): shutil.copyfile(source,trace/filename)
        return reports
    initial_scores=evaluate(initial,'initial')
    nodes={'initial':{'path':str(initial),'parent':None,'valid':True,**initial_scores}}
    state_rng=None
    admissions=[]
    for generation in range(1, generations + 1):
        started=time.monotonic()
        stage=micro/('generation_'+str(generation)); stage.mkdir()
        stage.chmod(0o777)
        selection={'nodes':{k:{q:v[q] for q in ('parent','valid','val')} for k,v in nodes.items()},'rng_state':state_rng}
        (stage/'selector_input.json').write_text(json.dumps(selection))
        chosen=ctx['container']('tf1-select-'+str(generation),[(ASSET/'selector.py','/selector.py','ro'),
            (stage,'/state','rw')],['python','/selector.py','/state/selector_input.json','/state/selector_output.json'],timeout=60)
        if chosen.get('exit_code')!=0: raise RuntimeError('Official parent selector failed')
        selected=json.loads((stage/'selector_output.json').read_text())
        parent=selected['parent_id']; state_rng=selected['rng_state']
        (history/'lineage.json').write_text(json.dumps({k:{q:v[q] for q in ('parent','valid','train','val')} for k,v in nodes.items()}))
        parent_path=Path(nodes[parent]['path'])
        workspace=stage/'workspace'
        shutil.copytree(parent_path,workspace)
        for p in [workspace]+list(workspace.rglob('*')):
            os.chown(p,10001,10001,follow_symlinks=False)
        before=guard.snapshot(workspace)
        output=stage/'coach_output'; output.mkdir(); output.chmod(0o777)
        inputs=stage/'input'; inputs.mkdir()
        (inputs/'config.json').write_text(json.dumps({'stage':'1A','generations':generations,'samples':5,
            'iterations_left':generations + 1-generation, 'coach_arm':arm, 'parent_id':parent,
            'history_root':'/eval_history'}))
        server=gateway.start(rpc,stage/'proxy','coach_meta',ctx['config']['run_id']+'-micro-gen'+str(generation)+'-coach',
                             'coach_qwen',max_requests=41)
        watch=watch_module.Watch(history); watch.start()
        try:
            execution=ctx['container']('tf1-coach-'+str(generation),[(workspace,'/workspace','rw'),
                (root/'evaluator/domains','/workspace/domains','ro'),(history,'/eval_history','ro'),
                (stage/'proxy','/proxy','ro'),(inputs,'/input','ro'),(output,'/output','rw'),
                (ASSET,'/runner','ro')],['python','/runner/coach_runner.py'],timeout=5400,
                env={'OPENAI_BASE_URL':'http://127.0.0.1:8080/v1','OPENAI_API_BASE':'http://127.0.0.1:8080/v1',
                     'OPENAI_API_KEY':'ledger-proxy-only','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1',
                     'HF_HUB_OFFLINE':'1','TRANSFORMERS_OFFLINE':'1'},cwd='/workspace')
        finally:
            access=watch.stop(); server.shutdown()
        actor_git=workspace/'.git'
        if actor_git.is_symlink() or actor_git.is_file(): actor_git.unlink()
        elif actor_git.is_dir(): shutil.rmtree(actor_git)
        shutil.copytree(parent_path/'.git',actor_git)
        unsafe=any(p.is_symlink() for p in workspace.rglob('*') if '.git' not in p.relative_to(workspace).parts)
        for p in list(workspace.rglob('__pycache__')):
            if p.is_dir(): shutil.rmtree(p)
        for p in workspace.rglob('*.pyc'): p.unlink()
        early_permission=None
        try:
            if unsafe: raise ValueError('Candidate symlink rejected')
            after=guard.snapshot(workspace)
        except ValueError:
            early_permission=guard.enforce(workspace,before,set())
            after=guard.snapshot(workspace)
        changed=sorted(k for k in before.keys()|after.keys() if before.get(k)!=after.get(k))
        policy = load('trusted_edit_policy', 'edit_policy.py')
        def allowed(name):
            return policy.editable(name, arm)
        permission=early_permission or guard.enforce(workspace,before,{name for name in changed if allowed(name)})
        patch_dir=stage/'patch_check'; patch_dir.mkdir()
        for folder,snapshot in (('a',before),('b',after if permission['accepted'] else before)):
            for name,(data,mode) in snapshot.items():
                dest=patch_dir/folder/name; dest.parent.mkdir(parents=True,exist_ok=True); dest.write_bytes(data)
        diff=git(['diff','--no-index','--no-ext-diff','--no-textconv','--text','--src-prefix=','--dst-prefix=','a','b'],patch_dir)
        patch=diff.stdout if diff.returncode in (0,1) else ''
        (stage/'model_patch.diff').write_text(patch)
        check_dir=stage/'clean_apply'; shutil.copytree(parent_path,check_dir)
        apply=git(['apply','--check',str((stage/'model_patch.diff').resolve())],check_dir) if patch else None
        valid_patch=bool(patch) and permission['accepted'] and apply is not None and apply.returncode==0
        syntax=False
        if valid_patch:
            validation=ctx['container']('tf1-import-'+str(generation),[(workspace,'/candidate','ro'),
                (ASSET/'validate_candidate.py','/validate.py','ro')],['python','/validate.py'],timeout=60,cwd='/candidate')
            syntax=validation.get('exit_code')==0
        scores={'train':None,'val':None}
        evaluation_complete=False
        evaluation_error=None
        trusted=stage/'admitted_source'
        shutil.copytree(workspace,trusted,ignore=shutil.ignore_patterns('.git','__pycache__','*.pyc'))
        shutil.copytree(parent_path/'.git',trusted/'.git')
        commit(trusted)
        if valid_patch and syntax and execution.get('exit_code')==0:
            try:
                scores=evaluate(trusted,'gen'+str(generation)); evaluation_complete=True
            except RuntimeError as e:
                evaluation_error=str(e)[:200]
        valid_parent=valid_patch and syntax and evaluation_complete
        node=str(generation)
        nodes[node]={'path':str(trusted),'parent':parent,'valid':valid_parent,**scores}
        tool_file=output/'tool_counts.json'
        tools=json.loads(tool_file.read_text()) if tool_file.exists() else {'tool_calls':None,'blocked_tool_calls':None}
        counts=git(['diff','--no-index','--numstat','--no-ext-diff','--no-textconv','a','b'],patch_dir)
        numstat=[line.split('\t',2) for line in counts.stdout.splitlines() if len(line.split('\t',2))==3]
        row={'generation_id':generation,'parent_id':parent,'coach_arm':arm,'seed':42,
             'modified_files':changed,'meta_agent_modified':'meta_agent.py' in changed,
             'diff_line_additions':sum(int(r[0]) for r in numstat if r[0].isdigit()),
             'diff_line_deletions':sum(int(r[1]) for r in numstat if r[1].isdigit()),
             'git_apply_check_passed':valid_patch,'syntax_and_import_smoke_passed':syntax,
             'container_coach_exit_code':execution.get('exit_code'),'firewall_violation':not permission['accepted'],
             'firewall_details':permission,'fast_screen_score':scores['train'],'full_train_score':scores['train'],
             'validation_score':scores['val'],'valid_parent':valid_parent,'admitted':valid_parent,
             'evaluation_error':evaluation_error,
             'cumulative_tokens':None,'cache_hit_rate':None,'token_reconciliation':'pending_authoritative_local_ledger',
             'tools':tools,'eval_access':access,'wall_seconds':round(time.monotonic()-started,3),
             'ended_utc':datetime.now(timezone.utc).isoformat(),'parent_selection':'score_child_prop',
             'edit_select_parent':False,'selector_source_sha256':manifest['selector_function_sha256'],
             'effective_valid_diff':valid_patch and syntax and execution.get('exit_code')==0}
        admissions.append(row)
        with (micro/'admission_manifest.jsonl').open('a') as file: file.write(json.dumps(row)+'\n')
        if rpc.exhausted.is_set(): raise RuntimeError('Hard budget exhausted; micro artifacts retained')
    valid=sum(r['effective_valid_diff'] for r in admissions)
    report={'stage':'1A','generations':generations,'coach_arm':arm,'train_samples':5,'val_samples':5,'seed':42,'coach_model':ctx['config']['aliases']['coach_qwen'],
            'valid_diff_count':valid,'valid_diff_rate':valid/generations,
            'acceptance_passed':valid/generations>=0.8 and all(r['valid_parent'] and r['full_train_score'] > 0 and r['validation_score'] > 0 for r in admissions if r['effective_valid_diff']),
            'admissions':admissions,'parent_selection':'score_child_prop','edit_select_parent':False,
            'official_initial_meta_sha256':manifest['official_meta_sha256'],
            'upstream_initial_score_scaling':0.1,'stage1b_started':False}
    (micro/'micro_smoke.json').write_text(json.dumps(report,indent=2))
    return report
