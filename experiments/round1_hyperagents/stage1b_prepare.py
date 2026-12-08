"""Freeze a source-only three-seed CPU bundle after the zero-cost prerequisites."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sqlite3
from infra.oss import bucket,BUCKET,PREFIX
from experiments.round1_hyperagents.stage1b_preflight import SPLIT_SHA,SEED_SHA
from experiments.round1_hyperagents.prepare_micro_artifact import SELECTOR_HEADER,SELECTOR_FOOTER

ROOT=Path(__file__).resolve().parents[2];SOURCE=ROOT/'experiments/round1_hyperagents'
UPSTREAM='59a68f672dfb92c74aeb7e61535d776fb36e172d'
POLICY={model:{'enable_thinking':True,'temperature':0,'stream_wall_seconds':3600,
    'reservation_tokens':300000,'reservation_mode':'qwen_text_wire_upper',
    'description':'Stage1B fixed thinking=true and temperature=0',
    'reservation_basis':'300k floor; JSON text wire bytes plus 4096+1024/message framing, model-native reasoning allowance and requested answer cap; long inputs increase reservation, bounded by native context/output limits; never an estimate of settled usage'}
    for model in ('qwen4-max','qwen3.6-plus-2026-04-02')}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True)
    parser.add_argument('--refresh-unsubmitted',action='store_true')
    parser.add_argument('--replay-from',type=Path);args=parser.parse_args()
    assert args.run_id.replace('-','').isalnum() and args.run_id.startswith('stage1b-')
    directory=ROOT/'work/stage1b'/args.run_id
    if directory.exists():
        assert args.refresh_unsubmitted and not any((directory/name).exists() for name in
            ('task.json','submission.log','submit.intent.json','coordinator')), 'Never refresh a submitted or uncertain Stage1B run'
        shutil.rmtree(directory/'bundle')
    release=json.loads((ROOT/'results/round1/stage1b_source/stage1a_release.json').read_text())
    assert release['stage1b_authorized'] and not release['stage1c_authorized']
    anchor=release['historical_ledger_anchor']
    assert hashlib.sha256((ROOT/'work/probe/ledger.sqlite').read_bytes()).hexdigest()==anchor['database_sha256']
    assert hashlib.sha256((ROOT/'work/probe/events.jsonl').read_bytes()).hexdigest()==anchor['append_only_events_sha256']
    subprocess.run([sys.executable,'-m','experiments.round1_hyperagents.stage1b_preflight'],cwd=ROOT,check=True)
    subprocess.run([sys.executable,'-m','experiments.round1_hyperagents.prepare_rootless_bundle',
                    '--run-id',args.run_id,'--stage','1B'],cwd=ROOT,check=True)
    directory.mkdir(parents=True,exist_ok=True);target=directory/'bundle';shutil.copytree(ROOT/'work/rootless_bundle',target)
    # rootless.py selects this same offline Dockerfile while building. Freeze
    # its final bytes now so the post-setup manifest check remains meaningful.
    shutil.copyfile(target/'Dockerfile.offline',target/'Dockerfile.cpu')
    target.chmod(0o700);runtime=target/'runtime';runtime.mkdir()
    (target/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}}))
    shutil.copytree(ROOT/'work/s0_contract_v2',target/'s0')
    shutil.copyfile(ROOT/'results/round1/stage1a_rev2/s0_contract_manifest.json',target/'s0-manifest.json')
    assert json.loads((target/'s0-manifest.json').read_text())['source_collection_sha256']==SEED_SHA
    for file in ('stage1b_driver.py','stage1b_runtime.py','stage1b_rpc.py','stage1b_rules.py','stage1b_assets.py',
                 'stage1b_coach_runner.py','coach_continuation.py','stage1b_container_selftest.py','stage1b_replay_driver.py','question_runner.py','sandbox_limits.py',
                 'firewall.py','edit_policy.py','eval_access_watch.py','validate_candidate.py','solver_runner.py',
                 'sdk_transport.py','tool_limits.py'):
        shutil.copyfile(SOURCE/file,runtime/file)
    actor_runtime=target/'actor_runtime';actor_runtime.mkdir()
    for file in ('stage1b_coach_runner.py','coach_continuation.py','question_runner.py','sdk_transport.py','tool_limits.py'):
        shutil.copyfile(SOURCE/file,actor_runtime/file)
    bridge_text=(SOURCE/'solver_runner.py').read_text()
    bridge_node=next(n for n in ast.parse(bridge_text).body if isinstance(n,ast.ClassDef) and n.name=='Bridge')
    (actor_runtime/'solver_runner.py').write_text('import http.client\nimport http.server\nimport socket\n\n'+ast.get_source_segment(bridge_text,bridge_node)+'\n')
    shutil.copyfile(SOURCE/'stage1b_worker.py',target/'stage1b_worker.py')
    meta=subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',UPSTREAM+':meta_agent.py'])
    (target/'official_meta_agent.py').write_bytes(meta)
    selector_source=subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',UPSTREAM+':utils/gl_utils.py'],text=True)
    node=next(n for n in ast.parse(selector_source).body if isinstance(n,ast.FunctionDef) and n.name=='select_parent')
    function=ast.get_source_segment(selector_source,node)
    header=SELECTOR_HEADER.replace('rng=random.Random(42)',"rng=random.Random(state['seed'])")
    (runtime/'selector.py').write_text(header+'\n'+function+'\n'+SELECTOR_FOOTER)
    for name in ('domains/report.py','domains/paper_review/utils.py'):
        data=subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',UPSTREAM+':'+name])
        path=target/'evaluator'/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
    split_path=ROOT/'results/round1/stage1a_smoke/split_manifest.json'
    assert hashlib.sha256(split_path.read_bytes()).hexdigest()==SPLIT_SHA
    splits=json.loads(split_path.read_text())
    for name in ('source_train','source_val'):
        src=ROOT/'work/evolution_data/paper_review'/(name+'.csv')
        assert hashlib.sha256(src.read_bytes()).hexdigest()==splits['domains']['paper_review']['splits'][name]['sha256']
        dest=target/'data/paper_review'/(name+'.csv');dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,dest)
    assert sorted(p.relative_to(target/'data').as_posix() for p in (target/'data').rglob('*') if p.is_file())==[
        'paper_review/source_train.csv','paper_review/source_val.csv']
    store=bucket();prefix=PREFIX+'stage1b/'+args.run_id+'/'
    def sign(method,key,kind=None):
        assert key.startswith(prefix)
        return store.sign_url(method,key,7*86400,headers={'Content-Type':kind} if kind else None)
    aliases={'coach_qwen':'qwen4-max','solver_qwen':'qwen3.6-plus-2026-04-02'}
    seeds={};plans=[];slot_count=0 if args.replay_from else 16384
    for i,seed in enumerate((42,43,44),1):
        name='s'+str(i);rpc_prefix=prefix+name+'/rpc/';run_id=args.run_id+'-'+name
        common={'name':name,'seed':seed,'run_id':run_id,'actor_uid':10000+i,'question_concurrency':8 if args.replay_from else 16,
                'hard_token_budget':80000000,'rpc_prefix':rpc_prefix,'aliases':aliases,'model_policy':POLICY}
        plans.append(common)
        slots=[{'put':sign('PUT',rpc_prefix+f'requests/{n:05d}.json','application/json'),
                'get':sign('GET',rpc_prefix+f'responses/{n:05d}.json')} for n in range(slot_count)]
        seeds[name]={**common,'slots':slots}
    status=prefix+'status.json';progress=prefix+'progress.json';results=prefix+'main-results.tar.gz'
    private={'stage':'1B','stage1c_authorized':False,'seeds':seeds,
        'status_put':sign('PUT',status,'application/json'),'progress_put':sign('PUT',progress,'application/json'),
        'results_put':sign('PUT',results,'application/octet-stream'),
        'seed_results_put':{name:sign('PUT',prefix+name+'/results.tar.gz','application/octet-stream') for name in seeds},
        'checkpoint_put':{name:[sign('PUT',prefix+name+f'/checkpoints/gen{g:02d}.tar.gz','application/octet-stream')
                               for g in range(16)] for name in seeds}}
    replay_counts={}
    if args.replay_from:
        old_plan=json.loads(args.replay_from.read_text());assert old_plan['stage']=='1B'
        assert old_plan['stage1c_authorized'] is False
        old_private=json.loads((Path(old_plan['bundle'])/'private-stage1b.json').read_text())
        for name in seeds:
            ledger=args.replay_from.parent/'coordinator'/name/'proxy/ledger.sqlite'
            db=sqlite3.connect('file:'+str(ledger)+'?mode=ro',uri=True)
            rows=[dict(request_id=r[0],state=r[1],reserved=r[2],used=r[3],**json.loads(r[4]))
                  for r in db.execute('SELECT * FROM events')];db.close()
            rows=[r for r in rows if r['state']=='settled' and r['role']=='solver_task']
            assert all(r['generation_id']==0 and r['split']=='train' for r in rows)
            assert len(rows)==len({r['question_id'] for r in rows})
            records={}
            for row in rows:
                ident=row['question_id'];slot=int(row['rpc_slot'].split(':')[1])
                digest=hashlib.sha256(ident.encode()).hexdigest()[:20]
                path=args.replay_from.parent/'retrieved'/name/'output/evaluations/g0-train/items'/digest/'output/result.json'
                original=json.loads(path.read_text()) if path.exists() else {}
                records[ident]={'get':old_private['seeds'][name]['slots'][slot]['get'],
                    'body_sha256':row['request_sha256'],'request_id':row['request_id'],'total_tokens':row['used'],
                    'has_original_prediction':original.get('status')=='completed','original_prediction':original.get('prediction')}
            file=target/('private-replay-'+name+'.json');file.write_text(json.dumps(records));file.chmod(0o600)
            replay_counts[name]=len(records)
        assert sum(replay_counts.values())>0
        private['replay_only']=True
    file=target/'private-stage1b.json';file.write_text(json.dumps(private));file.chmod(0o600)
    manifest={'stage':'1B','upstream_commit':UPSTREAM,'seed_sha256':SEED_SHA,'split_manifest_sha256':SPLIT_SHA,
        'runtime_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'official_meta_agent_sha256':hashlib.sha256(meta).hexdigest(),'selector_function_sha256':hashlib.sha256(function.encode()).hexdigest(),
        'files':{p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(target.rglob('*')) if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}}
    (target/'source-manifest.json').write_text(json.dumps(manifest,indent=2))
    plan={'stage':'1B','run_id':args.run_id,'bundle':str(target),'stage1c_authorized':False,'seeds':plans,
        'mode':'exact_response_replay_selftest' if args.replay_from else 'source_evolution',
        'replay_counts':replay_counts,
        'runtime_commit':manifest['runtime_commit'],
        'status_key':status,'progress_key':progress,'results_key':results,'slot_count_per_seed':slot_count,
        'seed_results_keys':{name:prefix+name+'/results.tar.gz' for name in seeds},
        'checkpoint_keys':{name:[prefix+name+f'/checkpoints/gen{g:02d}.tar.gz' for g in range(16)] for name in seeds},
        'bucket':BUCKET,'resource_profile':{'worker_cpu':12,'worker_memory_mb':24576,'worker_gpu':0,
            'global_api_concurrency':0 if args.replay_from else 32,'independent_seeds':3,
            'question_concurrency_per_seed':8 if args.replay_from else 16},
        'historical_ledger_anchor':anchor,'official_meta_agent_sha256':manifest['official_meta_agent_sha256'],
        'selector_function_sha256':manifest['selector_function_sha256']}
    (directory/'plan.json').write_text(json.dumps(plan,indent=2))
    print(json.dumps({'stage':'1B','status':'prepared_not_submitted','plan':str(directory/'plan.json'),
        'seeds':[42,43,44],'budget_each':80000000,'data_files':2,'gpu':0,'private_capabilities_printed':False}))


if __name__=='__main__':main()
