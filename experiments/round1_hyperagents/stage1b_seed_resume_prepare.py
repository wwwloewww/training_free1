"""Recover one terminated Gen0 seed while the other original seeds keep running."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import oss2
from infra.oss import bucket,PREFIX
from .stage1b_resume_prepare import read,rows
from .stage1b_collect import sha256

ROOT=Path(__file__).resolve().parents[2]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--from-plan',type=Path,required=True)
    parser.add_argument('--seed',choices=('s1','s2','s3'),required=True)
    parser.add_argument('--seed-output',type=Path,required=True)
    parser.add_argument('--seed-archive',type=Path,required=True)
    parser.add_argument('--run-id',required=True)
    args=parser.parse_args();old=read(args.from_plan);name=args.seed
    assert old['stage']=='1B' and not old['stage1c_authorized']
    state=read(args.seed_output/'seed_state.json')
    assert state['status']=='infrastructure_failed' and state['current_generation']==0
    assert not state.get('gen0') and not state['admissions']
    coordinator=Path(old.get('coordinator_root',args.from_plan.parent/'coordinator'))
    lock=(coordinator/'coordinator.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    ledgers={};pending={}
    for item in old['seeds']:
        seed=item['name'];ledgers[seed]=rows(coordinator/seed/'proxy/ledger.sqlite')
        failures={r['request_id']:r for r in map(json.loads,(coordinator/seed/'proxy/events.jsonl').read_text().splitlines())
                  if r.get('event')=='unknown_or_failed'}
        pending[seed]=[r['request_id'] for r in ledgers[seed] if r['state']=='pending']
        for ident in pending[seed]:
            assert failures[ident]['error_type']=='HTTPError' and failures[ident].get('partial_transport') is None
        if seed!=name:assert set(pending[seed])<=set(item.get('retained_pending_ids',[])), 'Another seed also needs explicit recovery'
    assert all(r['generation_id']==0 and r['split'] in ('train','val') for r in ledgers[name])
    subprocess.run([sys.executable,'-m','experiments.round1_hyperagents.stage1b_prepare','--run-id',args.run_id],cwd=ROOT,check=True)
    target=ROOT/'work/stage1b'/args.run_id;plan=read(target/'plan.json');bundle=Path(plan['bundle'])
    private=read(bundle/'private-stage1b.json');store=bucket()
    def sign(method,key,kind=None):
        assert key.startswith(PREFIX+'stage1b/') and '..' not in key.split('/')
        return store.sign_url(method,key,7*86400,headers={'Content-Type':kind} if kind else None)
    plans=[]
    for item in old['seeds']:
        seed=item['name'];cfg={**private['seeds'][seed],**item}
        cfg['retained_pending_ids']=pending[seed]
        if seed==name:
            prefix=item['rpc_prefix'];keys=[o.key for o in oss2.ObjectIterator(store,prefix=prefix+'requests/') if o.key.endswith('.json')]
            start=max(int(k.rsplit('/',1)[-1][:-5]) for k in keys)+1
            assert 0<start<16384
            cfg['slots']=[{'put':sign('PUT',prefix+f'requests/{n:05d}.json','application/json'),
                           'get':sign('GET',prefix+f'responses/{n:05d}.json')} for n in range(16384)]
            positives=[r for r in ledgers[seed] if (coordinator/seed/'proxy/response_journal'/(r['request_id']+'.json')).exists()]
            assert len(positives)==len({r['question_id'] for r in positives})
            positive_ids={r['question_id'] for r in positives};replay={};prior={};replacement={}
            mapped={r['replacement_of'] for r in ledgers[seed] if r.get('replacement_of')}
            for row in ledgers[seed]:
                ident=row['question_id'];slot=int(row['rpc_slot'].split(':')[1])
                if row in positives:
                    key=hashlib.sha256(ident.encode()).hexdigest()[:20]
                    output=args.seed_output/'evaluations'/('g0-'+row['split'])/'items'/key/'output/result.json'
                    prediction=read(output) if output.exists() else {}
                    replay[ident]={'get':cfg['slots'][slot]['get'],'original_slot':slot,'request_id':row['request_id'],
                        'body_sha256':row['request_sha256'],'has_original_prediction':prediction.get('status')=='completed',
                        'original_prediction':prediction.get('prediction')}
                else:
                    prior.setdefault(ident,[]).append({'request_id':row['request_id'],'state':row['state'],
                        'reserved':row['reserved'],'usage':row.get('usage')})
                    if ident not in positive_ids:
                        assert row['request_id'] not in mapped
                        replacement[ident]={'request_id':row['request_id'],'body_sha256':row['request_sha256']}
            cfg.update(resume_gen0=True,reuse_complete_gen0_cases=True,start_slot=start,replay_by_question=replay,
                prior_failed_accounting=prior,replacement_by_question=replacement,reconciliation_events=[],
                replacement_request_ids=sorted(mapped|{r['request_id'] for r in replacement.values()}),
                resume_provenance={'previous_run':old['run_id'],'previous_runtime_commit':old['runtime_commit'],
                    'archive_sha256':sha256(args.seed_archive),'successful_responses_retained':len(replay),
                    'new_scientific_seed':False,'start_slot':start,'producer_sha_check_pending':True})
        private['seeds'][seed]=cfg
        plans.append({**{key:cfg[key] for key in item},'retained_pending_ids':pending[seed],
                      'replacement_request_ids':cfg.get('replacement_request_ids',[])})
    private.update(active_seed_names=[name],restore_seeds={name:{'get':sign('GET',old['seed_results_keys'][name]),
        'sha256':sha256(args.seed_archive)}})
    file=bundle/'private-stage1b.json';file.write_text(json.dumps(private));file.chmod(0o600)
    origins={seed:old.get('seed_result_origins',{}).get(seed,str(args.from_plan.resolve())) for seed in ('s1','s2','s3')}
    origins[name]=str((target/'plan.json').resolve())
    plan.update(mode='single_seed_gen0_continuation',active_seed_names=[name],seeds=plans,
        coordinator_root=str(coordinator.resolve()),rate_limits=old['rate_limits'],
        worker_status_keys=list(dict.fromkeys([*old.get('worker_status_keys',[old['status_key']]),plan['status_key']])),
        seed_result_origins=origins,parent_worker_plan=str(args.from_plan.resolve()),
        prior_seed_archive={'name':name,'sha256':sha256(args.seed_archive),'producer_sha_check_pending':True},
        original_run_id=old.get('original_run_id',old['run_id']),original_runtime_commit=old.get('original_runtime_commit',old['runtime_commit']),
        original_archives=old.get('original_archives'),
        continuation_history=[*old.get('continuation_history',[]),{'run_id':old['run_id'],'runtime_commit':old['runtime_commit'],
            'archives':{name:{'sha256':sha256(args.seed_archive),'producer_sha_check_pending':True}}}])
    (target/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    print(json.dumps({'prepared':True,'active_seeds':[name],'replayed_or_reused_responses':len(replay),
        'new_bounded_replacements':len(replacement),'unknown_requests_retained':sum(map(len,pending.values())),
        'same_80m_ledgers':True,'plan':str(target/'plan.json')}))


if __name__=='__main__':main()
