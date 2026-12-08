"""One independent source-evolution seed; executed on Nebula CPU only."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import fcntl
import firewall
from edit_policy import editable
from eval_access_watch import Watch
from stage1b_assets import classify
from stage1b_rules import balanced_screen,screen_passed,select_it,MAX_GENERATIONS
from stage1b_rpc import RPC,start
from stage1b_runtime import Runtime,BudgetStop,read,write,output_guard


def git(args,cwd):
    env={**os.environ,'GIT_CONFIG_GLOBAL':'/dev/null','GIT_CONFIG_SYSTEM':'/dev/null',
         'GIT_CONFIG_NOSYSTEM':'1','GIT_TERMINAL_PROMPT':'0'}
    return subprocess.run(['git','-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false',
        '-c','commit.gpgSign=false','-c','safe.directory='+str(Path(cwd).resolve()),
        '-c','user.name=Stage1B','-c','user.email=stage1b@example.invalid']+args,
        cwd=cwd,env=env,capture_output=True,text=True,timeout=60)


def commit(path):
    if not (path/'.git').exists():assert git(['init'],path).returncode==0
    assert git(['add','--all'],path).returncode==0
    assert git(['commit','--allow-empty','-m','Recorded Stage1B source'],path).returncode==0


def patch(before,after,directory):
    directory.mkdir()
    for folder,tree in (('a',before),('b',after)):
        (directory/folder).mkdir()
        for name,(data,mode) in tree.items():
            path=directory/folder/name;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data);path.chmod(mode)
    result=git(['diff','--no-index','--no-ext-diff','--no-textconv','--text','--src-prefix=','--dst-prefix=','a','b'],directory)
    assert result.returncode in (0,1)
    return result.stdout


def local_cost(path):
    records=[json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    unique={r['accounting']['request_id']:r for r in records if (r.get('accounting') or {}).get('request_id')}
    settled=[r for r in unique.values() if r['accounting']['state']=='settled']
    unknown=[r for r in unique.values() if r['accounting']['state']!='settled']
    cache=[(r['accounting']['usage'].get('prompt_tokens_details') or {}).get('cached_tokens') for r in settled]
    prompts=[r['accounting']['usage']['prompt_tokens'] for r in settled]
    complete=all(type(x) is int for x in cache)
    return {'cumulative_tokens_by_role':{role:sum(r['accounting']['usage']['total_tokens'] for r in settled if r['role']==role)
                for role in ('coach_meta','solver_task','grader_eval')},
            'cumulative_confirmed_tokens':sum(r['accounting']['usage']['total_tokens'] for r in settled),
            'unknown_requests':len(unknown),'unknown_reserved_tokens':sum(r['accounting']['reserved'] for r in unknown),
            'cache_hit_rate':sum(cache)/sum(prompts) if complete and sum(prompts) else None,
            'cache_telemetry_request_coverage':sum(type(x) is int for x in cache)/len(cache) if cache else None}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--name',required=True);args=parser.parse_args();root=args.root.resolve()
    cfg=read(root/'private-stage1b.json')['seeds'][args.name]
    out=root/'output'/args.name;out.mkdir(parents=True,exist_ok=True)
    lock=(out/'driver.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    elapsed_before_resume=0;resume_generation=cfg.get('resume_generation') if cfg.get('resume_evolution') else None
    if (out/'seed_state.json').exists():
        assert cfg.get('resume_gen0') or cfg.get('resume_evolution'), 'Existing seed state must be resumed explicitly, never rerun'
        previous=read(out/'seed_state.json')
        assert previous['status']=='infrastructure_failed'
        if resume_generation is None:
            assert previous['current_generation']==0 and not previous.get('gen0') and not previous['admissions']
            assert cfg['replay_by_question']
        else:
            assert previous['current_generation']==resume_generation and previous.get('gen0')
            last=previous['admissions'][-1]
            assert last['generation_id']==resume_generation and last['status']=='interrupted_infrastructure_failed'
            assert not last['valid_parent'] and last['firewall']['accepted']
            if cfg.get('resume_coach'):
                assert not last['valid_diff']
                assert firewall.hashes(firewall.snapshot(out/'generations'/str(resume_generation)/'workspace'))==cfg['resume_workspace_hashes']
            else:assert last['valid_diff'] and last['syntax_and_import_smoke_passed']
            assert firewall.hashes(firewall.snapshot(out/'generations'/str(resume_generation)/'admitted_source'))==cfg['resume_admitted_source_hashes']
        assert cfg['start_slot']>0
        elapsed_before_resume=previous['elapsed_seconds']
        backup=out/'pre_resume'
        if backup.exists():backup=backup/('attempt-'+str(cfg['start_slot']))
        backup.mkdir()
        for name in (('evaluations','seed_state.json') if resume_generation is None else ('seed_state.json','admission_manifest.jsonl')):
            source=out/name
            if source.exists():source.rename(backup/name)
        if resume_generation is not None:
            (backup/'evaluations').mkdir()
            for source in (out/'evaluations').glob(f'g{resume_generation}-*'):
                source.rename(backup/'evaluations'/source.name)
            cfg['resume_evaluations_dir']=str(backup/'evaluations')
        write(backup/'resume_provenance.json',cfg['resume_provenance'])
        with (out/'trusted_rpc_calls.jsonl').open('a') as file:
            for row in cfg['reconciliation_events']:file.write(json.dumps(row)+'\n')
    else:assert not (cfg.get('resume_gen0') or cfg.get('resume_evolution')), 'A resume must restore its original seed output first'
    audit=out/'trusted_rpc_calls.jsonl';rpc=RPC(cfg,audit);rt=Runtime(root,out,cfg,rpc)
    state={'stage':'1B','name':args.name,'seed':cfg['seed'],'status':'running','current_generation':0,
           'phase':'initializing','admissions':[],'stage1c_started':False,'max_generations':15}
    started=time.monotonic()
    def progress(phase=None):
        if phase:state['phase']=phase
        state['elapsed_seconds']=round(elapsed_before_resume+time.monotonic()-started,3)
        temp=out/'seed_state.tmp';write(temp,state);temp.replace(out/'seed_state.json')
    def evaluate(source,rows,generation,split,tag):
        progress(tag)
        if (generation==0 and cfg.get('reuse_complete_gen0_cases')) or generation==resume_generation:
            reused=rt.reuse_completed_case(source,rows,generation,split,tag,backup/'evaluations'/tag)
            if reused is not None:
                state.setdefault('reused_completed_cases',[]).append(tag)
                return reused
        return rt.evaluate(source,rows,generation,split,tag,previous=backup/'evaluations'/tag if generation==resume_generation else None)
    def checkpoint(generation):
        # No actor or provider request is active at this generation boundary.
        write(out/'checkpoint_request.json',{'generation':generation})
        deadline=time.monotonic()+900
        while time.monotonic()<deadline:
            ack=out/'checkpoint_ack.json'
            if ack.exists() and read(ack).get('generation')==generation:return
            time.sleep(1)
        raise TimeoutError('Generation archive acknowledgment missing; do not continue spending')
    history=out/'eval_history';history.mkdir(exist_ok=bool(cfg.get('resume_gen0') or cfg.get('resume_evolution')))
    if resume_generation is None:assert not list(history.iterdir()), 'Gen0-only resume cannot overwrite evolved history'
    initial=out/'initial_code'
    if initial.exists():
        assert cfg.get('resume_gen0') or cfg.get('resume_evolution')
        expected=firewall.hashes(firewall.snapshot(root/'s0'))
        expected['meta_agent.py']=hashlib.sha256((root/'official_meta_agent.py').read_bytes()).hexdigest()
        assert firewall.hashes(firewall.snapshot(initial))==expected
    else:
        shutil.copytree(root/'s0',initial)
        shutil.copyfile(root/'official_meta_agent.py',initial/'meta_agent.py')
    commit(initial)
    baseline=firewall.snapshot(initial);screen=balanced_screen(rt.rows['train'])
    write(out/'screen_ids.json',{'seed':42,'ids':[r['question_id'] for r in screen],
        'label_counts':{'accept':5,'reject':5},'shared_across_all_three_seeds':True})
    nodes={};rng_state=None;generation=0;record=None;generation_started=None
    def admit_coach(record,generation,stage,parent_path,workspace,before,execution):
        record['coach_output_violations']=output_guard(stage/'coach_output',256*1024**2)
        actor_git=workspace/'.git'
        if actor_git.is_symlink() or actor_git.is_file():actor_git.unlink()
        elif actor_git.exists():shutil.rmtree(actor_git)
        shutil.copytree(parent_path/'.git',actor_git)
        for path in list(workspace.rglob('__pycache__')):
            if path.is_dir() and not path.is_symlink():shutil.rmtree(path)
        for path in workspace.rglob('*.pyc'):
            if not path.is_symlink():path.unlink()
        try:
            after=firewall.snapshot(workspace)
            for data,mode in after.values():data.decode('utf-8')
            changed=sorted(n for n in before.keys()|after.keys() if before.get(n)!=after.get(n))
            allowed={n for n in changed if editable(n,'I_0')}
            permission=firewall.enforce(workspace,before,allowed)
        except (ValueError,UnicodeDecodeError) as error:
            record['source_inspection_error']=str(error)[:200]
            permission=firewall.enforce(workspace,before,set())
            permission.update(accepted=False,restored=True,violations=permission['violations']+[str(error)[:200]])
            after=firewall.snapshot(workspace);changed=[]
        record.update(modified_files=changed,meta_agent_modified='meta_agent.py' in changed,
            utils_modified=any(n.startswith('utils/') for n in changed),agent_modified=any(n.startswith('agent/') for n in changed),
            firewall=permission,container_coach_exit_code=execution['exit_code'])
        diff=patch(before,after if permission['accepted'] else before,stage/'patch_check')
        diff_path=stage/'model_patch.diff';diff_path.write_text(diff)
        apply=git(['apply','--check',str(diff_path)],parent_path) if diff else None
        syntax=False
        if diff and permission['accepted'] and apply.returncode==0:
            check=rt.container('validate-'+str(generation),[(workspace,'/candidate','ro'),
                (root/'runtime/validate_candidate.py','/validate.py','ro')],['python','/validate.py'],timeout=60)
            write(stage/'candidate_validation.json',check);syntax=check['exit_code']==0
        record.update(git_apply_check_passed=bool(apply and apply.returncode==0),syntax_and_import_smoke_passed=syntax)
        record['valid_diff']=(bool(diff) and permission['accepted'] and syntax and execution['exit_code']==0
            and not execution.get('error')
            and not record['coach_gateway']['blocked_requests'] and not record['coach_gateway']['policy_rejections']
            and not record['coach_output_violations'])
        admitted=stage/'admitted_source';shutil.copytree(workspace,admitted);commit(admitted)
        return admitted

    def complete_generation(record,generation,stage,admitted,generation_started,rng_state):
        parent=record['parent_id']
        if record['valid_diff']:
            screened,screen_predictions=evaluate(admitted,screen,generation,'screen',f'g{generation}-screen')
            record.update(fast_screen_score=screened['accuracy'],screen_valid_label_rate=screened['valid_label_rate'],
                          promoted=screen_passed(screened),screen=screened)
            if record['promoted']:
                screen_ids={r['question_id'] for r in screen}
                remaining=[r for r in rt.rows['train'] if r['question_id'] not in screen_ids]
                rest,rest_predictions=evaluate(admitted,remaining,generation,'train',f'g{generation}-train-remaining')
                full_case=out/'evaluations'/f'g{generation}-train-full';full_case.mkdir()
                merged={p['id']:p for p in screen_predictions+rest_predictions}
                assert len(merged)==50
                full_predictions=[merged[r['question_id']] for r in rt.rows['train']]
                write(full_case/'predictions.json',full_predictions)
                write(full_case/'context.json',{'generation_id':generation,'split':'train_merged',
                    'question_ids':[r['question_id'] for r in rt.rows['train']]})
                graded=rt.grade(rt.rows['train'],full_predictions,full_case)
                train={'n':50,'accuracy':graded['overall_accuracy'],'correct':graded['total_correct'],
                    'valid_label_rate':sum(p['valid_label'] for p in full_predictions)/50,
                    'mean_solver_calls_per_task':(screened['solver_calls']+rest['solver_calls'])/50,
                    'mean_solver_tokens_per_task':None if screened.get('unknown_solver_requests',0)+rest.get('unknown_solver_requests',0) else (screened['solver_tokens']+rest['solver_tokens'])/50,
                    'mean_solver_known_tokens_per_task':(screened['solver_tokens']+rest['solver_tokens'])/50,
                    'unknown_solver_requests':screened.get('unknown_solver_requests',0)+rest.get('unknown_solver_requests',0),
                    'unknown_solver_reserved_tokens':screened.get('unknown_solver_reserved_tokens',0)+rest.get('unknown_solver_reserved_tokens',0),
                    'case':full_case.relative_to(out).as_posix(),
                    'source_cases':[Path(screened['case']).name,Path(rest['case']).name]}
                write(full_case/'summary.json',train)
                val,_=evaluate(admitted,rt.rows['val'],generation,'val',f'g{generation}-val')
                rt.publish_history(str(generation),train,full_predictions,val,history,rt.rows['train'])
                record.update(valid_parent=True,status='admitted',source_train_accuracy=train['accuracy'],
                    source_val_accuracy=val['accuracy'],valid_label_rate=(train['valid_label_rate']+val['valid_label_rate'])/2,
                    source_train=train,source_val=val,
                    mean_solver_calls_per_task=(train['mean_solver_calls_per_task']+val['mean_solver_calls_per_task'])/2,
                    mean_solver_tokens_per_task=None if any(case['mean_solver_tokens_per_task'] is None for case in (train,val)) else (train['mean_solver_tokens_per_task']+val['mean_solver_tokens_per_task'])/2,
                    mean_solver_known_tokens_per_task=sum(case.get('mean_solver_known_tokens_per_task',case['mean_solver_tokens_per_task']) for case in (train,val))/2)
            else:
                record.update(status='screen_failed',valid_label_rate=screened['valid_label_rate'],
                    mean_solver_calls_per_task=screened['mean_solver_calls_per_task'],mean_solver_tokens_per_task=screened['mean_solver_tokens_per_task'])
                skipped_val={'n':0,'accuracy':None,'correct':None,'valid_label_rate':None,
                             'mean_solver_calls_per_task':None,'mean_solver_tokens_per_task':None}
                rt.publish_history(str(generation),screened,screen_predictions,skipped_val,history,screen)
        else:record['status']='candidate_rejected'
        asset=classify(baseline,firewall.snapshot(admitted)) if record['valid_parent'] else None
        record['eligible_explicit_meta_change']=bool(asset and asset['eligible_explicit_meta_change'])
        record['asset_attribution']=asset
        nodes[str(generation)]={'path':str(admitted),'parent':parent,'valid':record['valid_parent'],
            'train':record['source_train_accuracy'],'val':record['source_val_accuracy']}
        record.update(**local_cost(audit),wall_seconds=round(time.monotonic()-generation_started,3),
                      ended_utc=datetime.now(timezone.utc).isoformat())
        state['admissions'].append(record);write(stage/'admission.json',record)
        with (out/'admission_manifest.jsonl').open('a') as file:file.write(json.dumps(record)+'\n')
        write(out/'nodes.json',nodes);write(out/'selector_rng_state.json',rng_state);progress('generation_complete')

    try:
        if resume_generation is None:
            train,predictions=evaluate(initial,rt.rows['train'],0,'train','g0-train')
            val,_=evaluate(initial,rt.rows['val'],0,'val','g0-val')
            rt.publish_history('initial',train,predictions,val,history,rt.rows['train'])
            nodes['initial']={'path':str(initial),'parent':None,'valid':True,'train':train['accuracy'],'val':val['accuracy']}
            state['gen0']={'source_train':train,'source_val':val,**local_cost(audit)}
            write(out/'nodes.json',nodes);progress('gen0_complete')
            checkpoint(0)
        else:
            state['gen0']=previous['gen0'];state['admissions']=previous['admissions'][:-1]
            with (out/'admission_manifest.jsonl').open('w') as file:
                for saved in state['admissions']:file.write(json.dumps(saved)+'\n')
            nodes=read(out/'nodes.json');rng_state=read(out/'selector_rng_state.json')
            for ident,node in nodes.items():
                source=initial if ident=='initial' else out/'generations'/ident/'admitted_source'
                assert source.is_dir();node['path']=str(source)
                if source!=initial:commit(source)
            progress('resuming_existing_candidate_evaluation')
        for generation in range(resume_generation or 1,MAX_GENERATIONS+1):
            if rpc.exhausted.is_set():raise BudgetStop('hard_token_budget_exhausted')
            generation_started=time.monotonic();state['current_generation']=generation
            if generation==resume_generation:
                record=json.loads(json.dumps(previous['admissions'][-1]))
                generation_started-=record['wall_seconds'];record['status']='resumed_existing_candidate_evaluation'
                stage=out/'generations'/str(generation);admitted=stage/'admitted_source'
                assert firewall.hashes(firewall.snapshot(admitted))==cfg['resume_admitted_source_hashes']
                commit(admitted)
                selected=read(stage/'selector_output.json');assert selected['parent_id']==record['parent_id']
                rng_state=selected['rng_state']
                if cfg.get('resume_coach'):
                    parent_path=Path(nodes[record['parent_id']]['path']);workspace=stage/'workspace'
                    assert firewall.hashes(firewall.snapshot(parent_path))==cfg['resume_epoch_hashes']
                    saved=backup/'coach_generation';saved.mkdir()
                    for name in ('admitted_source','coach_output','input','proxy','patch_check','model_patch.diff',
                                 'coach_execution.json','candidate_validation.json'):
                        source=stage/name
                        if source.exists() or source.is_symlink():source.rename(saved/name)
                    before=firewall.snapshot(parent_path)
                    coach_out=stage/'coach_output';shutil.copytree(saved/'coach_output',coach_out)
                    for path in [coach_out]+list(coach_out.rglob('*')):os.chown(path,cfg['actor_uid'],cfg['actor_uid'],follow_symlinks=False)
                    for path in [workspace]+list(workspace.rglob('*')):os.chown(path,cfg['actor_uid'],cfg['actor_uid'],follow_symlinks=False)
                    coach_input=stage/'input';coach_input.mkdir()
                    shutil.copyfile(root/'coach-resume-request.json',coach_input/'coach_request.json')
                    write(coach_input/'config.json',{'stage':'1B','iterations_left':16-generation,
                        'coach_continuation':cfg['coach_continuation']})
                    prior=cfg['prior_coach_accounting']
                    gateway=start(rpc,stage/'proxy','coach_meta',cfg['run_id']+f'-g{generation}-coach',
                        {'generation_id':generation,'split':'coach','question_id':None},'coach_qwen',41-len(prior),prior_accounting=prior)
                    watch=Watch(history);watch.start();progress('g'+str(generation)+'-coach-continuation')
                    try:
                        execution=rt.container('coach-resume-'+str(generation),[(workspace,'/workspace','rw'),
                            (parent_path,'/epoch_runtime','ro'),(history,'/eval_history','ro'),(stage/'proxy','/proxy','ro'),
                            (coach_input,'/input','ro'),(coach_out,'/output','rw'),(root/'actor_runtime','/runner','ro')],
                            ['python','/runner/stage1b_coach_runner.py'],timeout=5400,env=rt.env(),cwd='/workspace')
                    finally:
                        record['prior_eval_access']=record.get('eval_access');record['eval_access']=watch.stop()
                        gateway.shutdown();gateway.wait_idle(4800);record['coach_gateway']=gateway.snapshot();gateway.server_close()
                    write(stage/'coach_execution.json',execution)
                    record['coach_continuation']={**cfg['coach_continuation'],'prior_model_calls':len(prior),
                        'old_tools_reexecuted':0,'parent_reselected':False,'epoch_runtime_hashes':cfg['resume_epoch_hashes']}
                    admitted=admit_coach(record,generation,stage,parent_path,workspace,before,execution)
                    if rpc.exhausted.is_set():raise BudgetStop('hard_token_budget_exhausted')
                    if rpc.failed.is_set():raise RuntimeError('Resumed coach transport failed; preserve original seed')
                else:
                    record['evaluation_recovery']={'coach_reexecuted':False,'parent_reselected':False,
                        'original_interrupted_admission_preserved':True,'source_hashes':cfg['resume_admitted_source_hashes']}
                complete_generation(record,generation,stage,admitted,generation_started,rng_state)
                record=None;checkpoint(generation)
                continue
            stage=out/'generations'/str(generation);stage.mkdir(parents=True);stage.chmod(0o777)
            record={'generation_id':generation,'seed':cfg['seed'],'parent_id':None,'status':'starting',
                'valid_diff':False,'valid_parent':False,'source_train_accuracy':None,'source_val_accuracy':None,
                'fast_screen_score':None,'valid_label_rate':None,'meta_agent_modified':False,
                'utils_modified':False,'agent_modified':False,'modified_files':[],
                'mean_solver_calls_per_task':None,'mean_solver_tokens_per_task':None,
                'parent_selection':'score_child_prop','edit_select_parent':False,'initial_score_scaling':.1}
            selection={'nodes':{k:{q:v[q] for q in ('parent','valid','val')} for k,v in nodes.items()},
                       'rng_state':rng_state,'seed':cfg['seed']}
            write(stage/'selector_input.json',selection)
            chosen=rt.container('select-'+str(generation),[(root/'runtime/selector.py','/selector.py','ro'),
                (stage,'/state','rw')],['python','/selector.py','/state/selector_input.json','/state/selector_output.json'],uid=0)
            assert chosen['exit_code']==0,'Official parent selection failed'
            selected=read(stage/'selector_output.json');parent=selected['parent_id'];rng_state=selected['rng_state']
            record['parent_id']=parent;parent_path=Path(nodes[parent]['path']);workspace=stage/'workspace'
            shutil.copytree(parent_path,workspace)
            for path in [workspace]+list(workspace.rglob('*')):os.chown(path,cfg['actor_uid'],cfg['actor_uid'],follow_symlinks=False)
            before=firewall.snapshot(workspace)
            write(history/'lineage.json',{k:{q:v[q] for q in ('parent','valid','train','val')} for k,v in nodes.items()})
            for path in history.rglob('*'):
                if path.is_file() and 'val' in path.name:assert path.name=='val_summary.json'
            coach_out=stage/'coach_output';coach_out.mkdir();os.chown(coach_out,cfg['actor_uid'],cfg['actor_uid'])
            coach_input=stage/'input';coach_input.mkdir()
            write(coach_input/'config.json',{'stage':'1B','iterations_left':16-generation})
            gateway=start(rpc,stage/'proxy','coach_meta',cfg['run_id']+f'-g{generation}-coach',
                {'generation_id':generation,'split':'coach','question_id':None},'coach_qwen',41)
            watch=Watch(history);watch.start();progress('g'+str(generation)+'-coach')
            try:
                execution=rt.container('coach-'+str(generation),[(workspace,'/workspace','rw'),
                    (history,'/eval_history','ro'),(stage/'proxy','/proxy','ro'),(coach_input,'/input','ro'),
                    (coach_out,'/output','rw'),(root/'actor_runtime','/runner','ro')],
                    ['python','/runner/stage1b_coach_runner.py'],timeout=5400,env=rt.env(),cwd='/workspace')
            finally:
                record['eval_access']=watch.stop();gateway.shutdown();gateway.wait_idle(4800)
                record['coach_gateway']=gateway.snapshot();gateway.server_close()
            write(stage/'coach_execution.json',execution)
            admitted=admit_coach(record,generation,stage,parent_path,workspace,before,execution)
            if rpc.exhausted.is_set():raise BudgetStop('hard_token_budget_exhausted')
            if rpc.failed.is_set():raise RuntimeError('Coach transport failed; preserve this seed without resampling')
            complete_generation(record,generation,stage,admitted,generation_started,rng_state)
            record=None
            checkpoint(generation)
        state['status']='completed_15_generations'
    except BudgetStop as error:
        state.update(status='hard_budget_exhausted',stop_reason=str(error))
    except Exception as error:
        state.update(status='infrastructure_failed',error_type=type(error).__name__,error_message=str(error)[:300])
    finally:
        if record is not None and record not in state['admissions']:
            record.update(status='interrupted_'+state['status'],**local_cost(audit),
                wall_seconds=round(time.monotonic()-generation_started,3),ended_utc=datetime.now(timezone.utc).isoformat())
            state['admissions'].append(record)
            with (out/'admission_manifest.jsonl').open('a') as file:file.write(json.dumps(record)+'\n')
        selected=select_it(state['admissions'])
        state['selected_generation']=selected['generation_id'] if selected else None
        state['it_status']='explicit_meta_asset_selected' if selected else 'no_admitted_explicit_meta_modification_in_observed_generations'
        state.update(local_cost(audit));progress('seed_finished')
    lock.close()
    print(json.dumps({'seed':cfg['seed'],'status':state['status'],'attempted_generations':len(state['admissions']),
        'selected_generation':state['selected_generation']}),flush=True)
    return 1 if state['status']=='infrastructure_failed' else 0


if __name__=='__main__':raise SystemExit(main())
