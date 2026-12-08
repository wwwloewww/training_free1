"""Prepare a Gen0-only continuation, never a fresh scientific seed or ledger."""
import argparse
import fcntl
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import oss2
from infra.oss import bucket,PREFIX
from .firewall import snapshot,hashes

ROOT=Path(__file__).resolve().parents[2]


def read(path):return json.loads(Path(path).read_text())


def rows(path):
    db=sqlite3.connect('file:'+str(path)+'?mode=ro',uri=True)
    assert db.execute('SELECT budget FROM settings').fetchone()[0]==80000000
    result=[dict(request_id=r[0],state=r[1],reserved=r[2],used=r[3],**json.loads(r[4]))
            for r in db.execute('SELECT * FROM events ORDER BY rowid')]
    db.close();return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--from-plan',type=Path,required=True)
    parser.add_argument('--run-id',required=True);parser.add_argument('--dry-run',action='store_true');args=parser.parse_args()
    old=read(args.from_plan);assert old['stage']=='1B' and old.get('mode','source_evolution') in ('source_evolution','gen0_continuation')
    assert not old['stage1c_authorized'] and [s['seed'] for s in old['seeds']]==[42,43,44]
    coordinator=Path(old.get('coordinator_root',args.from_plan.parent/'coordinator'));assert (coordinator/'final.json').exists()
    lock=(coordinator/'coordinator.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    receipt=read(args.from_plan.parent/'retrieved/collection_receipt.json')
    assert receipt['terminal'] and receipt['exit_code']==1
    prior={};errors={};readiness={'stage':'1B','mode':'gen0_continuation','fresh_scientific_seeds':0,'new_model_calls':0,
                       'old_ledger_root_retained':True,'seeds':{},'ready_for_paid_resume':False}
    for name in ('s1','s2','s3'):
        out=args.from_plan.parent/'retrieved'/name/'output';state=read(out/'seed_state.json')
        assert state['status']=='infrastructure_failed' and state['current_generation']==0
        assert not state.get('gen0') and not state['admissions']
        ledger=rows(coordinator/name/'proxy/ledger.sqlite');prior[name]=ledger
        errors[name]={}
        for line in (coordinator/name/'proxy/events.jsonl').read_text().splitlines():
            event=json.loads(line)
            if event.get('event')=='unknown_or_failed':errors[name][event['request_id']]=event
        assert all(r['generation_id']==0 and r['split'] in ('train','val') and r['role']=='solver_task' for r in ledger)
        known=[r for r in ledger if r['state']=='settled' and (coordinator/name/'proxy/response_journal'/(r['request_id']+'.json')).exists()]
        assert len(known)==len({r['question_id'] for r in known})
        readiness['seeds'][name]={'retained_hard_budget':80000000,'completed_responses_to_replay':len(known),
            'unreconciled_requests':sum(r['state']!='settled' for r in ledger),
            'unknown_reserved_tokens':sum(r['reserved'] for r in ledger if r['state']!='settled'),
            'original_archive_sha256':receipt['archives'][name]['sha256']}
        for row in ledger:
            if row['state']!='settled':
                event=errors[name][row['request_id']]
                assert event['error_type']=='HTTPError' and event.get('partial_transport') is None
    readiness.update(ready_for_paid_resume=True,unknown_usage_released_or_waived=False,
        recovery_policy='All previous processes terminated; retain full unknown budget and issue at most one explicitly mapped replacement per failed request')
    target=ROOT/'work/stage1b'/args.run_id
    assert args.run_id.startswith('stage1b-') and args.run_id.replace('-','').isalnum()
    if args.dry_run:
        target.mkdir(parents=True,exist_ok=True);(target/'readiness.json').write_text(json.dumps(readiness,indent=2))
        print(json.dumps(readiness,indent=2));return
    # Existing unknown usage stays fully charged. No provider audit is invented.
    for name,ledger in prior.items():
        for row in ledger:
            positive=coordinator/name/'proxy/response_journal'/(row['request_id']+'.json')
            if not positive.exists():
                if row['state']=='settled':assert row['settlement_source']=='provider_audit_verified' and row['provider_audit_sha256']
    assert not target.exists() or sorted(p.name for p in target.iterdir())==['readiness.json']
    if target.exists():(target/'readiness.json').unlink();target.rmdir()
    subprocess.run([sys.executable,'-m','experiments.round1_hyperagents.stage1b_prepare','--run-id',args.run_id],cwd=ROOT,check=True)
    plan=read(target/'plan.json');bundle=Path(plan['bundle']);private=read(bundle/'private-stage1b.json');store=bucket()
    def sign(method,key,kind=None):
        assert key.startswith(PREFIX+'stage1b/') and '..' not in key.split('/')
        return store.sign_url(method,key,7*86400,headers={'Content-Type':kind} if kind else None)
    plans=[]
    for old_seed in old['seeds']:
        name=old_seed['name'];cfg={**private['seeds'][name],**old_seed}
        keys=[o.key for o in oss2.ObjectIterator(store,prefix=old_seed['rpc_prefix']+'requests/') if o.key.endswith('.json')]
        start=max(int(k.rsplit('/',1)[-1][:-5]) for k in keys)+1
        assert 0<start<16384
        cfg['slots']=[{'put':sign('PUT',old_seed['rpc_prefix']+f'requests/{n:05d}.json','application/json'),
                       'get':sign('GET',old_seed['rpc_prefix']+f'responses/{n:05d}.json')} for n in range(16384)]
        replay={};failed={};events=[];replacement={};retained=[]
        positive_ids={r['question_id'] for r in prior[name] if
            (coordinator/name/'proxy/response_journal'/(r['request_id']+'.json')).exists()}
        mapped_originals={r['replacement_of'] for r in prior[name] if r.get('replacement_of')}
        for row in prior[name]:
            ident=row['question_id'];slot=int(row['rpc_slot'].split(':')[1])
            positive=coordinator/name/'proxy/response_journal'/(row['request_id']+'.json')
            if positive.exists():
                key=hashlib.sha256(ident.encode()).hexdigest()[:20]
                output=args.from_plan.parent/'retrieved'/name/'output/evaluations'/('g0-'+row['split'])/'items'/key/'output/result.json'
                predicted=read(output) if output.exists() else {}
                replay[ident]={'get':cfg['slots'][slot]['get'],'original_slot':slot,
                    'request_id':row['request_id'],'body_sha256':row['request_sha256'],
                    'has_original_prediction':predicted.get('status')=='completed','original_prediction':predicted.get('prediction')}
            else:
                accounting={'request_id':row['request_id'],'state':row['state'],'reserved':row['reserved'],'usage':row.get('usage')}
                failed.setdefault(ident,[]).append(accounting)
                if ident not in positive_ids:
                    assert row['request_id'] not in mapped_originals
                    replacement[ident]={'request_id':row['request_id'],'body_sha256':row['request_sha256']}
                if row['state']=='pending':retained.append(row['request_id'])
                else:
                    events.append({'slot':slot,'role':row['role'],'run_id':row['run_id'],'generation_id':0,
                        'split':'train','question_id':ident,'status':502,'accounting':accounting,
                        'settlement_source':'provider_audit_verified','provider_audit_sha256':row['provider_audit_sha256']})
        assert len(replay)==len(positive_ids), 'This continuation supports one successful S0 call per question only'
        provenance={'original_run_id':old['run_id'],'original_runtime_commit':old['runtime_commit'],
            'original_seed_archive_sha256':receipt['archives'][name]['sha256'],'replayed_successes':len(replay),
            'reconciled_prior_failures':len(events),'retained_unknown_failures':len(retained),
            'bounded_replacement_requests':len(replacement),'new_scientific_seed':False,'start_slot':start,
            'initial_source_hashes':hashes(snapshot(args.from_plan.parent/'retrieved'/name/'output/initial_code'))}
        cfg.update(resume_gen0=True,start_slot=start,replay_by_question=replay,prior_failed_accounting=failed,
                   reconciliation_events=events,resume_provenance=provenance,replacement_by_question=replacement,
                   retained_pending_ids=retained,replacement_request_ids=sorted(mapped_originals|{r['request_id'] for r in replacement.values()}))
        private['seeds'][name]=cfg
        plans.append({**{k:cfg[k] for k in old_seed},'retained_pending_ids':retained,
                      'replacement_request_ids':cfg['replacement_request_ids']})
    private['restore_seeds']={name:{'get':sign('GET',old['seed_results_keys'][name]),
        'sha256':receipt['archives'][name]['sha256']} for name in ('s1','s2','s3')}
    file=bundle/'private-stage1b.json';file.write_text(json.dumps(private));file.chmod(0o600)
    limits=read(ROOT/'results/round1/stage1b_source/verified_rate_limits.json')
    plan.update(mode='gen0_continuation',seeds=plans,coordinator_root=str(coordinator.resolve()),
        original_run_id=old.get('original_run_id',old['run_id']),original_runtime_commit=old.get('original_runtime_commit',old['runtime_commit']),
        original_archives=old.get('original_archives',receipt['archives']),rate_limits={model:value['model_limit'] for model,value in limits['limits'].items()},
        resume_summary=readiness,
        continuation_history=[*old.get('continuation_history',[]),{
            'run_id':old['run_id'],'runtime_commit':old['runtime_commit'],'archives':receipt['archives']}])
    (target/'plan.json').write_text(json.dumps(plan,indent=2));(target/'readiness.json').write_text(json.dumps(readiness,indent=2))
    print(json.dumps({'prepared':True,'mode':'gen0_continuation','new_scientific_seeds':0,'same_80m_ledgers':True,
        'ready_for_submission':True,'provider_calls':0,'plan':str(target/'plan.json')}))


if __name__=='__main__':main()
