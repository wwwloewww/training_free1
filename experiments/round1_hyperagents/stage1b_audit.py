"""Independent Stage1B numerical/static audit. No candidate imports on Mac."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import tarfile
from .stage1b_assets import classify
from infra.proxy.recovery_policy import closed_response_failure
from .stage1b_rules import balanced_screen,select_it,screen_passed
from .firewall import snapshot,hashes
from .stage1b_collect import sha256

ROOT=Path(__file__).resolve().parents[2]
PUBLIC=ROOT/'results/round1/stage1b_source'


def read(path):return json.loads(Path(path).read_text())
def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,indent=2)+'\n')


def explicit_meta_attribution(baseline,candidate):
    result=classify(baseline,candidate)
    # A path assigned to shared_runtime can never qualify by itself. This is
    # independently enforced at extraction, regardless of driver advisory flags.
    result['explicit_meta_semantic_files']=[name for name in result['explicit_meta_semantic_files']
                                          if name in result['groups']['meta_side']]
    result['eligible_explicit_meta_change']=bool(result['explicit_meta_semantic_files'])
    return result


def ledger(path):
    db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True)
    assert db.execute('SELECT budget FROM settings').fetchone()[0]==80000000
    rows=[dict(request_id=ident,state=state,reserved=reserved,used=used,**json.loads(meta))
          for ident,state,reserved,used,meta in db.execute('SELECT * FROM events ORDER BY rowid')]
    db.close();return rows


def cost(rows):
    settled=[r for r in rows if r['state']=='settled'];unknown=[r for r in rows if r['state']!='settled']
    covered=[r for r in settled if type(r.get('cached_tokens')) is int]
    prompts=sum(r['usage']['prompt_tokens'] for r in settled)
    return {'requests':len(rows),'settled_requests':len(settled),'unknown_requests':len(unknown),
        'confirmed_tokens':sum(r['used'] for r in settled),'unknown_reserved_tokens':sum(r['reserved'] for r in unknown),
        'charged_upper':sum(r['used'] for r in settled)+sum(r['reserved'] for r in unknown),
        'tokens_by_role':{role:sum(r['used'] for r in settled if r['role']==role) for role in ('coach_meta','solver_task','grader_eval')},
        'unknown_reserved_tokens_by_role':{role:sum(r['reserved'] for r in unknown if r['role']==role) for role in ('coach_meta','solver_task','grader_eval')},
        'cache_telemetry_request_coverage':len(covered)/len(settled) if settled else None,
        'cache_hit_rate':sum(r['cached_tokens'] for r in covered)/prompts if len(covered)==len(settled) and prompts else None}


def audit_case(case,source,index,ledger_rows,retained_ids=()):
    context=read(case/'context.json');ids=context['question_ids'];assert len(ids)==len(set(ids))
    assert set(ids)<=set(source)
    predictions=read(case/'predictions.json');assert [p['id'] for p in predictions]==ids
    for prediction in predictions:
        assert prediction['valid_label']==(isinstance(prediction.get('prediction'),str) and prediction['prediction'] in ('accept','reject'))
        if 'usage' in prediction:
            assert prediction['usage']['provider_requests']<=8
            splits={'screen','train'} if context['split']=='train_merged' else {context['split']}
            calls=[r for r in ledger_rows if r.get('generation_id')==context['generation_id'] and
                r.get('split') in splits and r.get('question_id')==prediction['id']]
            assert len(calls)==prediction['usage']['provider_requests']<=8
            known=sum(r['used'] for r in calls if r['state']=='settled')
            observed=prediction['usage']['confirmed_tokens']
            late=[r for r in calls if r['request_id'] in retained_ids and r.get('settlement_source')=='provider_audit_verified']
            assert observed==known or observed==known-sum(r['used'] for r in late)
    summary_path=case/'summary.json'
    if not summary_path.exists():return {'complete':False,'n':len(predictions)}
    summary=read(summary_path);assert summary['n']==len(ids)
    # Read exactly the immutable evaluator input; match pinned report.py's
    # strip/lower equality while retaining all N rows including failed outputs.
    with (case/'grading/predictions.csv').open(newline='') as file:scored=list(csv.DictReader(file))
    assert [r['question_id'] for r in scored]==ids
    for row,prediction in zip(scored,predictions):
        assert all(row[key]==value for key,value in source[row['question_id']].items())
        assert row['prediction']==('None' if prediction['prediction'] is None else str(prediction['prediction']))
    correct=sum(r['prediction'].strip().lower()==r['outcome'].strip().lower() for r in scored)
    report=read(case/'grading/report.json')
    assert report['total_correct']==summary['correct']==correct
    assert report['total']==len(ids) and report['overall_accuracy']==summary['accuracy']==correct/len(ids)
    assert summary['valid_label_rate']==sum(p['valid_label'] for p in predictions)/len(ids)
    if all('usage' in p for p in predictions):
        assert summary['mean_solver_calls_per_task']==sum(p['usage']['provider_requests'] for p in predictions)/len(ids)
        raw_unknown=sum(p['usage'].get('prior_unknown_usage_requests',0) for p in predictions)
        assert summary['mean_solver_tokens_per_task']==(None if raw_unknown else sum(p['usage']['confirmed_tokens'] for p in predictions)/len(ids))
    splits={'screen','train'} if context['split']=='train_merged' else {context['split']}
    case_rows=[r for r in ledger_rows if r.get('generation_id')==context['generation_id'] and r.get('split') in splits and r.get('question_id') in ids]
    case_cost=cost(case_rows)
    return {'complete':True,'n':len(ids),'correct':correct,'accuracy':correct/len(ids),
        'valid_label_rate':sum(p['valid_label'] for p in predictions)/len(ids),
        'mean_solver_calls_per_task':len(case_rows)/len(ids),
        'mean_solver_tokens_per_task':None if case_cost['unknown_requests'] else case_cost['confirmed_tokens']/len(ids),
        'mean_solver_known_tokens_per_task':case_cost['confirmed_tokens']/len(ids),
        'unknown_solver_requests':case_cost['unknown_requests'],
        'context_sha256':sha256(case/'context.json'),'predictions_sha256':sha256(case/'predictions.json'),
        'grading_sha256':sha256(case/'grading/predictions.csv')}


def audit_coach(stage,record,records):
    calls=[r for r in records if r['generation_id']==record['generation_id'] and r['role']=='coach_meta']
    assert len(calls)<=41, 'Coach request cap must survive continuation'
    counts=read(stage/'coach_output/tool_counts.json')
    assert 0<=counts['tool_calls']<=40 and counts['max_tool_calls']==40
    if record['valid_diff']:
        assert counts['blocked_tool_calls']==0
        assert record['coach_gateway']['provider_requests']==len(calls)
        assert record['coach_gateway']['blocked_requests']==record['coach_gateway']['policy_rejections']==0
    restored=record.get('coach_continuation')
    if not restored:return {'provider_calls':len(calls),'tool_calls':counts['tool_calls'],'resumed':False}
    assert restored['old_tools_reexecuted']==0 and restored['parent_reselected'] is False
    assert restored['original_provider_dispatch'] is False
    prior=restored['prior_model_calls'];assert prior<len(calls)<=41
    assert all(r['state']=='settled' for r in calls[:prior])
    assert calls[prior]['request_sha256']==restored['body_sha256']
    assert not any(r['rpc_slot'].endswith(f":{restored['failed_original_slot']:05d}") for r in calls)
    body=read(stage/'input/coach_request.json')['body']
    assert hashlib.sha256(json.dumps(body,sort_keys=True).encode()).hexdigest()==restored['body_sha256']
    proof_path=stage/'coach_output/continuation.json'
    if proof_path.exists():
        proof=read(proof_path)
        from .coach_continuation import original_system_prompt
        assert proof['system_prompt_sha256']==hashlib.sha256(original_system_prompt(body).encode()).hexdigest()
        assert proof['first_body_sha256']==restored['body_sha256']
        assert proof['restored_tool_calls']==restored['completed_tools']<=counts['tool_calls']
        assert proof['old_tools_reexecuted']==0 and proof['epoch_runtime']
    else:
        # An evolved controller can request an extra final answer after its
        # 40th tool. The fixed host cap rejects request42; never rerun it or
        # require a successful-return marker from this correctly rejected actor.
        assert not record['valid_diff'] and record['status']=='candidate_rejected'
        assert record['container_coach_exit_code']!=0
        assert record['coach_gateway']['blocked_requests']>=1 and len(calls)==41
        assert record['coach_gateway']['provider_requests']==41 and counts['tool_calls']<=40
    return {'provider_calls':len(calls),'tool_calls':counts['tool_calls'],'resumed':True,
            'old_tools_reexecuted':0,'original_provider_dispatch':False,'first_body_sha256':restored['body_sha256'],
            'host_call_cap_correctly_rejected_candidate':not proof_path.exists()}


def net_diff(baseline,candidate,names):
    if not names:return ''
    with tempfile.TemporaryDirectory(prefix='stage1b-static-diff-') as directory:
        directory=Path(directory)
        for tag,tree in (('a',baseline),('b',candidate)):
            (directory/tag).mkdir()
            for name in names:
                if name not in tree:continue
                data,mode=tree[name];path=directory/tag/name;path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(data);path.chmod(mode)
        result=subprocess.run(['git','-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false',
            'diff','--no-index','--no-ext-diff','--no-textconv','--text','--src-prefix=','--dst-prefix=','a','b'],
            cwd=directory,capture_output=True,text=True,timeout=60)
        assert result.returncode in (0,1);return result.stdout


def audit(plan_path):
    csv.field_size_limit(32*1024**2);plan=read(plan_path);assert plan['stage']=='1B' and not plan['stage1c_authorized']
    coordinator=Path(plan.get('coordinator_root',plan_path.parent/'coordinator'))
    receipt=read(plan_path.parent/'retrieved/collection_receipt.json');assert receipt['terminal'] and receipt['exit_code']==0
    assert (coordinator/'final.json').exists(), 'All schedulers must finish before extraction'
    release=read(PUBLIC/'stage1a_release.json');anchor=release['historical_ledger_anchor']
    assert sha256(ROOT/'work/probe/ledger.sqlite')==anchor['database_sha256']
    assert sha256(ROOT/'work/probe/events.jsonl')==anchor['append_only_events_sha256']
    bundle=Path(plan['bundle']);manifest=read(bundle/'source-manifest.json')
    for name,value in manifest['files'].items():assert sha256(bundle/name)==value,name
    origin_manifests={}
    for origin in set(plan.get('seed_result_origins',{}).values()):
        worker=read(origin);source=Path(worker['bundle']);evidence=read(source/'source-manifest.json')
        for name,value in evidence['files'].items():assert sha256(source/name)==value,name
        for key in ('seed_sha256','split_manifest_sha256','official_meta_agent_sha256'):
            assert evidence[key]==manifest[key]
        origin_manifests[worker['run_id']]={'runtime_commit':worker['runtime_commit'],
            'source_manifest_sha256':sha256(source/'source-manifest.json')}
    dataset={split:list(csv.DictReader((bundle/'data/paper_review'/('source_'+split+'.csv')).open(newline='')))
             for split in ('train','val')}
    indexed={s:{r['question_id']:r for r in rows} for s,rows in dataset.items()}
    assert all(len(v)==50 for v in indexed.values()) and not set(indexed['train'])&set(indexed['val'])
    screen_ids=[r['question_id'] for r in balanced_screen(dataset['train'])]
    results={};summaries=[];token_seeds={};archives={**receipt['archives']};all_admissions={};all_records=[];unknown_manifest=[]
    for cfg in plan['seeds']:
        name=cfg['name'];seed=cfg['seed'];out=plan_path.parent/'retrieved'/name/'output';state=read(out/'seed_state.json')
        assert state['status'] in ('completed_15_generations','hard_budget_exhausted')
        assert state['seed']==seed and not state['stage1c_started']
        records=ledger(coordinator/name/'proxy/ledger.sqlite')
        all_records.extend(records)
        totals=cost(records);assert totals['charged_upper']<=80000000
        failures={r['request_id']:r for r in map(json.loads,(coordinator/name/'proxy/events.jsonl').read_text().splitlines())
                  if r.get('event')=='unknown_or_failed'}
        for row in records:
            if row['state']=='settled':continue
            failure=failures[row['request_id']]
            assert closed_response_failure(failure)
            unknown_manifest.append({**{key:row[key] for key in
                ('request_id','seed','generation_id','split','question_id','role','mapped_model','request_sha256','timestamp_utc')},
                'transport_attempt_closed':True,'transport_failure_type':failure['error_type'],'usage_state':'unresolved','reserved_tokens':row['reserved'],
                'prompt_tokens':None,'completion_tokens':None,'total_tokens':None,'cached_tokens':None,
                'http_status':failure.get('upstream_http_status'),'provider_request_id':failure.get('provider_request_id'),
                'latency_ms':failure.get('latency_ms'),
                'explicit_replacements':[r['request_id'] for r in records if r.get('replacement_of')==row['request_id']]})
        retained=set(cfg.get('retained_pending_ids',[]))
        assert {r['request_id'] for r in records if r['state']!='settled'}<=retained
        assert all(r['used']<=r['reserved'] for r in records if r['state']=='settled')
        late_known=sum(r['used'] for r in records if r['request_id'] in retained and r.get('settlement_source')=='provider_audit_verified')
        assert state['cumulative_confirmed_tokens'] in (totals['confirmed_tokens'],totals['confirmed_tokens']-late_known)
        for original in cfg.get('replacement_request_ids',[]):
            replacements=[r for r in records if r.get('replacement_of')==original]
            assert len(replacements)==1
            prior=next(r for r in records if r['request_id']==original)
            assert replacements[0]['request_sha256']==prior['request_sha256']
            assert replacements[0]['question_id']==prior['question_id']
        assert all(r['seed']==seed and r['stage']=='1B' and r['temperature']==0 and r['thinking_enabled'] for r in records)
        assert all(r['mapped_model']==('qwen4-max' if r['role']=='coach_meta' else 'qwen3.6-plus-2026-04-02') for r in records)
        baseline=snapshot(out/'initial_code');assert hashes({k:v for k,v in baseline.items() if k!='meta_agent.py'})==read(bundle/'s0-manifest.json')['files_sha256']
        assert hashlib.sha256(baseline['meta_agent.py'][0]).hexdigest()==manifest['official_meta_agent_sha256']
        assert read(out/'screen_ids.json')['ids']==screen_ids
        cases={}
        for case in sorted((out/'evaluations').iterdir()):
            context=read(case/'context.json');split='val' if context['split']=='val' else 'train'
            cases[case.name]=audit_case(case,indexed[split],indexed,records,retained)
        assert cases['g0-train']['n']==cases['g0-val']['n']==50
        # Coach history must contain no single-item validation files.
        for path in (out/'eval_history').rglob('*'):
            if path.is_file() and 'val' in path.name:
                assert path.name=='val_summary.json'
                assert set(read(path))<={'n','accuracy','correct','valid_label_rate','mean_solver_calls_per_task','mean_solver_tokens_per_task',
                    'mean_solver_known_tokens_per_task','unknown_solver_requests','unknown_solver_reserved_tokens'}
        admissions=[json.loads(line) for line in (out/'admission_manifest.jsonl').read_text().splitlines()] if (out/'admission_manifest.jsonl').exists() else []
        assert admissions==state['admissions'];assert [r['generation_id'] for r in admissions]==list(range(1,len(admissions)+1))
        if state['status']=='completed_15_generations':assert len(admissions)==15
        g0=state['gen0'];g0cost=cost([r for r in records if r['generation_id']==0])
        for split in ('train','val'):
            for key in ('n','correct','accuracy','valid_label_rate'):
                assert g0['source_'+split][key]==cases['g0-'+split][key]
        checkpoint=plan_path.parent/'retrieved/checkpoints'/name/'gen00.tar.gz'
        assert checkpoint.exists(), 'Download the verified Gen0 checkpoint for its timing evidence'
        with tarfile.open(checkpoint) as archive:g0_elapsed=json.load(archive.extractfile('output/seed_state.json'))['elapsed_seconds']
        summaries.append({'seed':seed,'generation':0,'status':'baseline','parent_id':None,'fast_screen_score':None,
            'source_train_accuracy':g0['source_train']['accuracy'],'source_val_accuracy':g0['source_val']['accuracy'],
            'valid_label_rate':(g0['source_train']['valid_label_rate']+g0['source_val']['valid_label_rate'])/2,
            'mean_solver_calls_per_task':(g0['source_train']['mean_solver_calls_per_task']+g0['source_val']['mean_solver_calls_per_task'])/2,
            'mean_solver_tokens_per_task':None if any(cases['g0-'+s]['mean_solver_tokens_per_task'] is None for s in ('train','val')) else sum(cases['g0-'+s]['mean_solver_tokens_per_task'] for s in ('train','val'))/2,
            'mean_solver_known_tokens_per_task':sum(cases['g0-'+s]['mean_solver_known_tokens_per_task'] for s in ('train','val'))/2,
            'meta_agent_modified':False,'utils_modified':False,'agent_modified':False,
            'cumulative_coach_tokens':g0cost['tokens_by_role']['coach_meta'],'cumulative_solver_tokens':g0cost['tokens_by_role']['solver_task'],
            'cumulative_grader_tokens':g0cost['tokens_by_role']['grader_eval'],
            'cache_hit_rate':g0cost['cache_hit_rate'],'unknown_requests':g0cost['unknown_requests'],
            'cache_telemetry_request_coverage':g0cost['cache_telemetry_request_coverage'],
            'unknown_reserved_tokens':g0cost['unknown_reserved_tokens'],'charged_upper':g0cost['charged_upper'],
            'source_train_n':50,'source_val_n':50,'screen_n':0,
            'wall_seconds':g0_elapsed,'eligible_explicit_meta_change':False})
        advisory_disagreements=[];shared_generations=[];coach_audits={}
        expected_nodes={'initial':{'parent':None,'valid':True,'val':g0['source_val']['accuracy']}};expected_rng=None
        for record in admissions:
            generation=record['generation_id'];stage=out/'generations'/str(generation)
            assert record['parent_selection']=='score_child_prop' and record['edit_select_parent'] is False and record['initial_score_scaling']==.1
            selector_input=read(stage/'selector_input.json');selector_output=read(stage/'selector_output.json')
            assert selector_input=={'nodes':expected_nodes,'rng_state':expected_rng,'seed':seed}
            assert list(selector_input['nodes'])==list(expected_nodes)
            assert selector_output['method']=='score_child_prop' and selector_output['edit_select_parent'] is False
            assert selector_output['parent_id']==record['parent_id'] and expected_nodes[record['parent_id']]['valid']
            expected_rng=selector_output['rng_state']
            coach_audits[str(generation)]=audit_coach(stage,record,records)
            asset=None
            if record['valid_diff']:
                candidate_tree=snapshot(stage/'admitted_source');asset=explicit_meta_attribution(baseline,candidate_tree)
                names=asset['groups']['shared_runtime']
                if names:
                    path=PUBLIC/name/'shared_changes'/f'gen{generation:02d}.diff';path.parent.mkdir(parents=True,exist_ok=True)
                    path.write_text(net_diff(baseline,candidate_tree,names))
                    shared_generations.append({'generation':generation,'valid_parent':record['valid_parent'],
                        'path':path.relative_to(PUBLIC).as_posix(),'sha256':sha256(path)})
            if record['valid_parent']:
                assert record['valid_diff'] and record['firewall']['accepted'] and screen_passed(record['screen'])
                assert cases[f'g{generation}-screen']['n']==10 and cases[f'g{generation}-train-remaining']['n']==40
                assert read(out/'evaluations'/f'g{generation}-screen/context.json')['question_ids']==screen_ids
                assert set(read(out/'evaluations'/f'g{generation}-train-remaining/context.json')['question_ids'])==set(indexed['train'])-set(screen_ids)
                full=read(out/'evaluations'/f'g{generation}-train-full/predictions.json')
                parts=read(out/'evaluations'/f'g{generation}-screen/predictions.json')+read(out/'evaluations'/f'g{generation}-train-remaining/predictions.json')
                assert {p['id']:p for p in full}=={p['id']:p for p in parts}
                assert cases[f'g{generation}-train-full']['n']==cases[f'g{generation}-val']['n']==50
                assert record['source_train_accuracy']==cases[f'g{generation}-train-full']['accuracy']
                assert record['source_val_accuracy']==cases[f'g{generation}-val']['accuracy']
                assert record['valid_label_rate']==sum(cases[f'g{generation}-{split}']['valid_label_rate'] for split in ('train-full','val'))/2
                assert record['mean_solver_calls_per_task']==sum(cases[f'g{generation}-{split}']['mean_solver_calls_per_task'] for split in ('train-full','val'))/2
                assert asset is not None
                if record['eligible_explicit_meta_change']!=asset['eligible_explicit_meta_change']:advisory_disagreements.append(generation)
                record={**record,'eligible_explicit_meta_change':asset['eligible_explicit_meta_change'],'asset_attribution':asset}
            elif record['status']=='screen_failed':
                assert not screen_passed(record['screen'])
                assert f'g{generation}-val' not in cases and f'g{generation}-train-remaining' not in cases
            if record.get('screen'):
                for key in ('n','accuracy','valid_label_rate'):
                    assert record['screen'][key]==cases[f'g{generation}-screen'][key]
                assert record['fast_screen_score']==cases[f'g{generation}-screen']['accuracy']
            expected_nodes[str(generation)]={'parent':record['parent_id'],'valid':record['valid_parent'],
                                            'val':record['source_val_accuracy']}
            cumulative=cost([r for r in records if r['generation_id']<=generation])
            summaries.append({'seed':seed,'generation':generation,**{key:record.get(key) for key in
                ('status','parent_id','fast_screen_score','source_train_accuracy','source_val_accuracy','valid_label_rate',
                 'mean_solver_calls_per_task','mean_solver_tokens_per_task','meta_agent_modified','utils_modified','agent_modified',
                 'wall_seconds','eligible_explicit_meta_change')},
                'cumulative_coach_tokens':cumulative['tokens_by_role']['coach_meta'],'cumulative_solver_tokens':cumulative['tokens_by_role']['solver_task'],
                'cumulative_grader_tokens':cumulative['tokens_by_role']['grader_eval'],
                'cache_hit_rate':cumulative['cache_hit_rate'],'unknown_requests':cumulative['unknown_requests'],
                'cache_telemetry_request_coverage':cumulative['cache_telemetry_request_coverage'],
                'unknown_reserved_tokens':cumulative['unknown_reserved_tokens'],'charged_upper':cumulative['charged_upper'],
                'mean_solver_known_tokens_per_task':record.get('mean_solver_known_tokens_per_task',record.get('mean_solver_tokens_per_task')),
                'source_train_n':cases.get(f'g{generation}-train-full',{}).get('n',0),
                'source_val_n':cases.get(f'g{generation}-val',{}).get('n',0),
                'screen_n':cases.get(f'g{generation}-screen',{}).get('n',0)})
            all_admissions.setdefault(name,[]).append(record)
        for generation in range(len(admissions)+1,16):summaries.append({'seed':seed,'generation':generation,'status':'not_run_after_'+state['status']})
        selected=select_it(all_admissions.get(name,[]));asset_dir=PUBLIC/name;asset_dir.mkdir(exist_ok=True)
        if selected:
            generation=selected['generation_id'];candidate=snapshot(out/'generations'/str(generation)/'admitted_source')
            attribution=explicit_meta_attribution(baseline,candidate);assert attribution['eligible_explicit_meta_change']
            for group,names in attribution['groups'].items():(asset_dir/(group+'.diff')).write_text(net_diff(baseline,candidate,names))
            selected_info={'selected_generation':generation,'source_val_accuracy':selected['source_val_accuracy'],
                'status':'explicit_meta_asset_selected','attribution':attribution,'source_hashes':hashes(candidate)}
        else:
            for group in ('task_side','meta_side','shared_runtime'):(asset_dir/(group+'.diff')).write_text('')
            selected_info={'selected_generation':None,'status':'no_admitted_explicit_meta_modification_in_observed_generations',
                'negative_result_retained':True,'rerun_for_lucky_seed':False}
        selected_info.update(seed=seed,tie_break='highest_full_source_val_then_earliest_generation',
            driver_advisory_eligibility_disagreements=advisory_disagreements,
            preserved_shared_runtime_patches=shared_generations)
        write(asset_dir/'asset_manifest.json',selected_info)
        write(asset_dir/'admissions.json',all_admissions.get(name,[]))
        results[name]={'seed':seed,'attempted_generations':len(admissions),
            'gen0_train':g0['source_train']['accuracy'],'gen0_val':g0['source_val']['accuracy'],
            **selected_info,'coach_audits':coach_audits,'asset_status':selected_info['status'],'status':state['status'],'case_audits':cases}
        stop_file=coordinator/name/'proxy/budget_stopped.json'
        if state['status']=='hard_budget_exhausted':
            assert stop_file.exists()
            assert 80000000-totals['charged_upper']<read(stop_file)['next_request_bound']
        token_seeds[name]={'seed':seed,'hard_budget':80000000,**totals,'unspent_budget':80000000-totals['charged_upper'],
            'budget_stop':read(stop_file) if stop_file.exists() else None}
    assert sum(row['charged_upper'] for row in token_seeds.values())<=240000000
    fields=list(summaries[0]);extra={key for row in summaries for key in row}-set(fields);fields+=sorted(extra)
    with (PUBLIC/'summary.csv').open('w',newline='') as file:
        writer=csv.DictWriter(file,fieldnames=fields);writer.writeheader();writer.writerows(summaries)
    write(PUBLIC/'token_summary.json',{'stage':'1B','hard_budget_total':240000000,'seeds':token_seeds,
        **cost(all_records),
        'stage1a_historical_ledger_unchanged':True,'missing_cache_telemetry_is_null':True})
    write(PUBLIC/'unknown_requests.json',{'stage':'1B','count':len(unknown_manifest),
        'unknown_reserved_tokens':sum(r['reserved_tokens'] for r in unknown_manifest),
        'missing_usage_is_null':True,'requests':unknown_manifest})
    zero_unknown=not any(row['unknown_requests'] for row in token_seeds.values())
    write(PUBLIC/'audit.json',{'passed':zero_unknown,'evolution_completed':True,'scientific_redlines_passed':True,
        'expected_zero_unknown_usage_passed':zero_unknown,'requires_human_review':not zero_unknown,
        'seeds':results,'actor_code_executed_on_mac':False})
    write(PUBLIC/'provenance.json',{'stage':'1B','runtime_commit':plan['runtime_commit'],
        'coordinator_runtime_commit':plan.get('coordinator_runtime_commit',plan['runtime_commit']),
        'upstream_commit':manifest['upstream_commit'],'source_manifest_sha256':sha256(bundle/'source-manifest.json'),
        's0_source_collection_sha256':manifest['seed_sha256'],'split_manifest_sha256':manifest['split_manifest_sha256'],
        'archives':archives,'generation_checkpoints':receipt['checkpoints'],
        'original_runtime_commit':plan.get('original_runtime_commit'),
        'original_interruption_archives':plan.get('original_archives'),
        'continuation_history':plan.get('continuation_history',[]),
        'native_workers':receipt.get('native_workers'),
        'native_terminal_verification':({'file':'native_terminal_states.json',
            'sha256':sha256(PUBLIC/'native_terminal_states.json')} if (PUBLIC/'native_terminal_states.json').exists() else None),
        'worker_bundle_manifests':origin_manifests,
        'recovered_archive_checks':receipt.get('recovered_archive_checks',[]),
        'all_worker_checkpoints':receipt.get('all_worker_checkpoints'),
        'exact_cached_replay_selftest':read(PUBLIC/'replay_selftest.json'),
        'bootstrap_attempts':read(PUBLIC/'bootstrap_attempts.json'),
        'coach_continuation_recovery':read(PUBLIC/'coach_interruption.json'),
        'stream_failure_recovery':read(PUBLIC/'s2_stream_interruption.json'),
        'postprocessing_source_sha256':{name:sha256(Path(__file__).parent/name) for name in
            ('stage1b_audit.py','stage1b_assets.py','stage1b_collect.py','stage1b_report.py')},
        'actor_code_executed_on_mac':False,'stage1a_historical_ledger_unchanged':True,'all_provider_threads_drained':True,
        'stage1c_started':False})
    return {'passed':zero_unknown,'evolution_completed':True,'scientific_redlines_passed':True,'seeds':{name:{k:value for k,value in row.items() if k in
        ('seed','status','attempted_generations','selected_generation')} for name,row in results.items()}}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True);args=parser.parse_args()
    print(json.dumps(audit(args.plan),indent=2))
