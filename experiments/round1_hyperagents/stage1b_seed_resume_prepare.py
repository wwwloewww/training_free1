"""Recover one terminated seed without rerunning a completed coach or generation."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import shutil
import oss2
from infra.oss import bucket,PREFIX
from infra.proxy.recovery_policy import closed_response_failure
from .stage1b_resume_prepare import read,rows
from .stage1b_collect import sha256
from .firewall import snapshot,hashes

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--from-plan',type=Path,required=True)
    parser.add_argument('--seed',choices=('s1','s2','s3'),required=True)
    parser.add_argument('--seed-output',type=Path,required=True)
    parser.add_argument('--seed-archive',type=Path,required=True)
    parser.add_argument('--run-id',required=True)
    parser.add_argument('--coordinator-plan',type=Path)
    parser.add_argument('--current-plan',type=Path)
    parser.add_argument('--coach-request',type=Path)
    args=parser.parse_args();old=read(args.from_plan);name=args.seed
    current=read(args.current_plan) if args.current_plan else old
    coach=bool(args.coach_request)
    assert old['stage']=='1B' and not old['stage1c_authorized']
    state=read(args.seed_output/'seed_state.json')
    generation=state['current_generation'];assert state['status']=='infrastructure_failed'
    if generation==0:assert not state.get('gen0') and not state['admissions']
    else:
        last=state['admissions'][-1]
        assert last['generation_id']==generation and last['status']=='interrupted_infrastructure_failed'
        assert not last['valid_parent'] and last['firewall']['accepted']
        if coach:assert not last['valid_diff']
        else:assert last['valid_diff'] and last['syntax_and_import_smoke_passed']
        assert read(args.seed_output/'generations'/str(generation)/'selector_output.json')['parent_id']==last['parent_id']
    prior_receipt=args.from_plan.parent/'retrieved/collection_receipt.json'
    producer_checked=prior_receipt.exists() and read(prior_receipt).get('archives',{}).get(name,{}).get('sha256')==sha256(args.seed_archive)
    if generation and not coach:assert producer_checked,'Post-coach recovery requires a producer-verified final archive'
    coordinator=Path(old.get('coordinator_root',args.from_plan.parent/'coordinator'))
    if not args.coordinator_plan:
        lock=(coordinator/'coordinator.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        assert (coordinator/'final.json').exists(), 'Offline recovery requires a fully drained prior coordinator'
    else:
        host_plan=read(args.coordinator_plan);assert Path(host_plan['coordinator_root'])==coordinator
    ledgers={};pending={}
    for item in current['seeds']:
        seed=item['name'];ledgers[seed]=rows(coordinator/seed/'proxy/ledger.sqlite')
        if args.coordinator_plan and seed!=name:
            pending[seed]=item.get('retained_pending_ids',[])
            continue
        failures={r['request_id']:r for r in map(json.loads,(coordinator/seed/'proxy/events.jsonl').read_text().splitlines())
                  if r.get('event')=='unknown_or_failed'}
        pending[seed]=[r['request_id'] for r in ledgers[seed] if r['state']=='pending']
        for ident in pending[seed]:
            assert closed_response_failure(failures[ident])
        if seed!=name:assert set(pending[seed])<=set(item.get('retained_pending_ids',[])), 'Another seed also needs explicit recovery'
    active_records=[r for r in ledgers[name] if r['generation_id']==generation and r['role']==('coach_meta' if coach else 'solver_task')]
    assert active_records and all(r['split'] in (('coach',) if coach else ('train','val','screen')) for r in active_records)
    if coach:
        request=read(args.coach_request);assert request['context']=={'generation_id':generation,'split':'coach','question_id':None}
        assert request['seed']==state['seed'] and request['role']=='coach_meta'
        assert len(active_records)<41 and all(r['state']=='settled' for r in active_records)
        stage=args.seed_output/'generations'/str(generation);epoch=args.seed_output/'generations'/last['parent_id']/'admitted_source' if last['parent_id']!='initial' else args.seed_output/'initial_code'
        assert (epoch/'meta_agent.py').read_bytes()==(args.seed_output/'initial_code/meta_agent.py').read_bytes()
        assert (epoch/'agent/llm.py').read_bytes()==(args.seed_output/'initial_code/agent/llm.py').read_bytes()
        counts=read(stage/'coach_output/tool_counts.json');assert counts['blocked_tool_calls']==0 and 0<=counts['tool_calls']<40
        assert hashes(snapshot(stage/'workspace'))==hashes(snapshot(stage/'admitted_source'))
        # Require durable proof this final attempted slot never reserved/dispatched.
        failed_slot=json.loads((args.seed_output/'trusted_rpc_calls.jsonl').read_text().splitlines()[-1])['slot']
        stopped=read(coordinator/name/'responses'/f'{failed_slot:05d}.json')
        assert stopped['status']==502 and stopped.get('accounting') is None and stopped['payload']['error']['code']=='RateBoundExceedsQuota'
        assert not any(r['rpc_slot']==name+f':{failed_slot:05d}' for r in ledgers[name])
    if generation:
        assert all(r['state']=='settled' or r['request_id'] in pending[name] for r in active_records)
        assert not coach or all(r['state']=='settled' for r in active_records)
    subprocess.run([sys.executable,'-m','experiments.round1_hyperagents.stage1b_prepare','--run-id',args.run_id],cwd=ROOT,check=True)
    target=ROOT/'work/stage1b'/args.run_id;plan=read(target/'plan.json');bundle=Path(plan['bundle'])
    private=read(bundle/'private-stage1b.json');store=bucket()
    def sign(method,key,kind=None):
        assert key.startswith(PREFIX+'stage1b/') and '..' not in key.split('/')
        return store.sign_url(method,key,7*86400,headers={'Content-Type':kind} if kind else None)
    if coach:
        physical=next(i for i in old['seeds'] if i['name']==name)
        original_request=json.loads(store.get_object(physical['rpc_prefix']+f'requests/{failed_slot:05d}.json').read())
        assert original_request==request, 'Continuation must use the actual refused OSS request'
    plans=[]
    for item in current['seeds']:
        seed=item['name'];cfg={**private['seeds'][seed],**item}
        cfg['retained_pending_ids']=pending[seed]
        if seed==name:
            prefix=item['rpc_prefix'];keys=[o.key for o in oss2.ObjectIterator(store,prefix=prefix+'requests/') if o.key.endswith('.json')]
            start=max(int(k.rsplit('/',1)[-1][:-5]) for k in keys)+1
            assert 0<start<16384
            cfg['slots']=[{'put':sign('PUT',prefix+f'requests/{n:05d}.json','application/json'),
                           'get':sign('GET',prefix+f'responses/{n:05d}.json')} for n in range(16384)]
            positives=[r for r in active_records if (coordinator/seed/'proxy/response_journal'/(r['request_id']+'.json')).exists()]
            if not coach:assert len(positives)==len({r['question_id'] for r in positives})
            positive_ids={r['question_id'] for r in positives};replay={};prior={};replacement={}
            mapped={r['replacement_of'] for r in ledgers[seed] if r.get('replacement_of')}
            for row in ([] if coach else active_records):
                ident=row['question_id'];slot=int(row['rpc_slot'].split(':')[1])
                if row in positives:
                    key=hashlib.sha256(ident.encode()).hexdigest()[:20]
                    tag='train-remaining' if generation and row['split']=='train' else row['split']
                    output=args.seed_output/'evaluations'/f'g{generation}-{tag}'/'items'/key/'output/result.json'
                    prediction=read(output) if output.exists() else {}
                    replay[ident]={'get':cfg['slots'][slot]['get'],'original_slot':slot,'request_id':row['request_id'],
                        'body_sha256':row['request_sha256'],'has_original_prediction':prediction.get('status')=='completed',
                        'original_prediction':prediction.get('prediction')}
                else:
                    prior.setdefault(ident,[]).append({'request_id':row['request_id'],'state':row['state'],
                        'reserved':row['reserved'],'usage':row.get('usage')})
                    if ident not in positive_ids:
                        assert row['request_id'] not in mapped and not row.get('replacement_of'), 'No replacement chains'
                        replacement[ident]={'request_id':row['request_id'],'body_sha256':row['request_sha256']}
            cfg.update(resume_gen0=generation==0,resume_evolution=generation>0,resume_generation=generation,
                replay_generation=generation,reuse_complete_gen0_cases=generation==0,start_slot=start,replay_by_question=replay,
                resume_admitted_source_hashes=hashes(snapshot(args.seed_output/'generations'/str(generation)/'admitted_source')) if generation else None,
                prior_failed_accounting=prior,replacement_by_question=replacement,reconciliation_events=[],
                replacement_request_ids=sorted(mapped|{r['request_id'] for r in replacement.values()}),
                resume_provenance={'previous_run':old['run_id'],'previous_runtime_commit':old['runtime_commit'],
                    'archive_sha256':sha256(args.seed_archive),'successful_responses_retained':len(replay),
                    'new_scientific_seed':False,'start_slot':start,'producer_sha_check_pending':not producer_checked,
                    'resumed_generation':generation,'coach_reexecuted':False if generation else None,'parent_reselected':False})
            if coach:
                cfg.update(resume_coach=True,resume_workspace_hashes=hashes(snapshot(stage/'workspace')),
                    resume_epoch_hashes=hashes(snapshot(epoch)),
                    prior_coach_accounting=[{k:r[k] for k in ('request_id','state','reserved','usage')} for r in active_records],
                    coach_continuation={'completed_tools':counts['tool_calls'],
                        'body_sha256':hashlib.sha256(json.dumps(request['body'],sort_keys=True).encode()).hexdigest(),
                        'failed_original_slot':failed_slot,'original_provider_dispatch':False})
                shutil.copyfile(args.coach_request,bundle/'coach-resume-request.json')
                (bundle/'coach-resume-request.json').chmod(0o600)
                shutil.copytree(epoch,bundle/'coach-resume-epoch',ignore=shutil.ignore_patterns('.git'))
                shutil.copytree(stage/'workspace',bundle/'coach-resume-workspace',ignore=shutil.ignore_patterns('.git'))
        private['seeds'][seed]=cfg
        plans.append({**{key:cfg[key] for key in item},'retained_pending_ids':pending[seed],
                      'replacement_request_ids':cfg.get('replacement_request_ids',[])})
    private.update(active_seed_names=[name],restore_seeds={name:{'get':sign('GET',old['seed_results_keys'][name]),
        'sha256':sha256(args.seed_archive)}})
    file=bundle/'private-stage1b.json';file.write_text(json.dumps(private));file.chmod(0o600)
    origins={seed:current.get('seed_result_origins',{}).get(seed,str((args.current_plan or args.from_plan).resolve())) for seed in ('s1','s2','s3')}
    origins[name]=str((target/'plan.json').resolve())
    plan.update(mode='single_seed_coach_continuation' if coach else 'single_seed_evaluation_continuation' if generation else 'single_seed_gen0_continuation',active_seed_names=[name],seeds=plans,
        coordinator_root=str(coordinator.resolve()),rate_limits=old['rate_limits'],
        serialize_oversized_traffic_bounds=current.get('serialize_oversized_traffic_bounds',False),
        worker_status_keys=list(dict.fromkeys([*current.get('worker_status_keys',[current['status_key']]),plan['status_key']])),
        seed_result_origins=origins,parent_worker_plan=str(args.from_plan.resolve()),
        prior_seed_archive={'name':name,'sha256':sha256(args.seed_archive),'producer_sha_check_pending':not producer_checked},
        original_run_id=old.get('original_run_id',old['run_id']),original_runtime_commit=old.get('original_runtime_commit',old['runtime_commit']),
        original_archives=old.get('original_archives'),
        continuation_history=[*old.get('continuation_history',[]),{'run_id':old['run_id'],'runtime_commit':old['runtime_commit'],
            'archives':{name:{'sha256':sha256(args.seed_archive),'producer_sha_check_pending':not producer_checked}}}])
    if args.coordinator_plan:
        assert set(plan['worker_status_keys'])==set(host_plan['worker_status_keys'])
        plan['coordinator_runtime_commit']=host_plan['coordinator_runtime_commit']
        plan['serialize_oversized_traffic_bounds']=host_plan.get('serialize_oversized_traffic_bounds',False)
    assert rows(coordinator/name/'proxy/ledger.sqlite')==ledgers[name], 'Stopped seed ledger changed during preparation'
    (target/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    print(json.dumps({'prepared':True,'active_seeds':[name],'replayed_or_reused_responses':len(replay),
        'new_bounded_replacements':len(replacement),'unknown_requests_retained':sum(map(len,pending.values())),
        'same_80m_ledgers':True,'plan':str(target/'plan.json')}))


if __name__=='__main__':main()
