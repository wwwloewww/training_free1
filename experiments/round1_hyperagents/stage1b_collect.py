"""Read bounded Stage1B artifacts through OSS CLI; never import actor code."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile
import shutil


def sha256(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as file:
        while block:=file.read(1024**2):value.update(block)
    return value.hexdigest()


def download(plan,key,path,optional=False):
    assert key.startswith(plan['status_key'].rsplit('/',1)[0]+'/')
    path.parent.mkdir(parents=True,exist_ok=True)
    partial=path.with_suffix(path.suffix+'.partial')
    result=subprocess.run(['ossutil','cp','oss://'+plan['bucket']+'/'+key,str(partial),'-f'],
                          capture_output=True,text=True,timeout=600)
    if result.returncode:
        partial.unlink(missing_ok=True)
        if optional and ('NoSuchKey' in result.stdout+result.stderr or 'does not exist' in result.stdout+result.stderr):return False
        raise RuntimeError('Stage1B OSS CLI read failed; no automatic job resubmission')
    partial.replace(path);return True


def unpack(path,destination):
    if destination.exists():
        # A previous partial extraction must never silently merge with a new run.
        assert json.loads((destination/'extraction_complete.json').read_text())['sha256']==sha256(path)
        return
    destination.mkdir()
    with tarfile.open(path) as archive:
        members=archive.getmembers()
        assert len(members)<=300000 and sum(m.size for m in members)<=16*1024**3
        for member in members:
            name=Path(member.name)
            assert not name.is_absolute() and '..' not in name.parts and name.parts[0]=='output'
            assert member.isfile() or member.isdir(), 'Archive special path rejected'
        archive.extractall(destination,filter='data')
    (destination/'extraction_complete.json').write_text(json.dumps({'sha256':sha256(path),'actor_code_executed':False}))


def _collect_worker(plan_path,all_checkpoints=False):
    plan=json.loads(plan_path.read_text());assert plan['stage']=='1B' and plan['stage1c_authorized'] is False
    dest=plan_path.parent/'retrieved';dest.mkdir(exist_ok=True)
    if not download(plan,plan['status_key'],dest/'status.json',optional=True):
        return {'stage':'1B','terminal':False,'phase':'worker_setup_or_queued'}
    status=json.loads((dest/'status.json').read_text())
    if not status.get('terminal'):
        progress={}
        if download(plan,plan['progress_key'],dest/'progress.json',optional=True):
            progress=json.loads((dest/'progress.json').read_text())
        return {'stage':'1B','terminal':False,'status':progress.get('status','starting'),
            'sandbox_selftest':progress.get('sandbox_selftest'),
            'seeds':{name:{key:value for key,value in row.items() if key in
                ('seed','status','phase','current_generation','elapsed_seconds','cumulative_confirmed_tokens',
                 'unknown_requests','selected_generation')} for name,row in progress.get('seeds',{}).items()},
            'checkpoints':{name:len(rows) for name,rows in progress.get('checkpoints',{}).items()}}
    records={};main=dest/'main-results.tar.gz'
    if not main.exists() or sha256(main)!=status['archive_sha256']:
        download(plan,plan['results_key'],main)
    assert sha256(main)==status['archive_sha256'];unpack(main,dest/'main')
    records['main']={'sha256':sha256(main),'verified':True}
    summary=json.loads((dest/'main/output/stage1b_summary.json').read_text())
    for name,artifact in status['seed_artifacts'].items():
        path=dest/(name+'-results.tar.gz')
        if not path.exists() or sha256(path)!=artifact['sha256']:
            download(plan,plan['seed_results_keys'][name],path)
        assert sha256(path)==artifact['sha256'];unpack(path,dest/name)
        records[name]={'sha256':sha256(path),'verified':True}
    checkpoints=[]
    for name,rows in summary.get('checkpoints',{}).items():
        for row in rows:
            generation=row['generation'];value={'seed':name,**row,'verified_by_download':False}
            if all_checkpoints:
                path=dest/'checkpoints'/name/f'gen{generation:02d}.tar.gz'
                if not path.exists():download(plan,plan['checkpoint_keys'][name][generation],path)
                assert sha256(path)==row['sha256'];value['verified_by_download']=True
            checkpoints.append(value)
    receipt={'stage':'1B','terminal':True,'status':summary['status'],'exit_code':status['exit_code'],
        'archives':records,'checkpoints':checkpoints,'actor_code_executed_on_mac':False,
        'seeds':{name:{k:v for k,v in row.items() if k in ('seed','status','selected_generation','it_status',
            'cumulative_confirmed_tokens','unknown_requests','error_type','error_message')}
            for name,row in summary.get('seeds',{}).items()},
        'error_type':summary.get('error_type'),'error_message':summary.get('error_message')}
    (dest/'collection_receipt.json').write_text(json.dumps(receipt,indent=2));return receipt


def collect(plan_path,all_checkpoints=False):
    plan_path=Path(plan_path).resolve();plan=json.loads(plan_path.read_text())
    if not plan.get('seed_result_origins'):return _collect_worker(plan_path,all_checkpoints)
    plans={plan_path:plan};pending=[plan_path]
    while pending:
        path=pending.pop();cfg=plans[path]
        references=[*cfg.get('seed_result_origins',{}).values()]
        if cfg.get('parent_worker_plan'):references.append(cfg['parent_worker_plan'])
        for ref in references:
            source=Path(ref).resolve()
            assert source.is_relative_to(Path(__file__).resolve().parents[2]/'work/stage1b')
            if source not in plans:
                plans[source]=json.loads(source.read_text());pending.append(source)
    workers={path:_collect_worker(path,all_checkpoints) for path in plans}
    seeds={};checkpoints={}
    for name,origin in plan['seed_result_origins'].items():
        result=workers[Path(origin).resolve()]
        seeds[name]=result.get('seeds',{}).get(name,{'seed':{'s1':42,'s2':43,'s3':44}[name],
            'status':'infrastructure_failed' if result.get('terminal') else 'starting',
            'phase':result.get('phase',result.get('status'))})
        points=result.get('checkpoints',{})
        checkpoints[name]=(sum(r['seed']==name for r in points) if isinstance(points,list) else points.get(name,0))
    if not all(r.get('terminal') for r in workers.values()):
        return {'stage':'1B','terminal':False,'status':'independent_seed_workers_running',
                'seeds':seeds,'checkpoints':checkpoints}
    dest=plan_path.parent/'retrieved';archives={};points=[];recovered=[];tasks={};worker_points={}
    for path,cfg in plans.items():
        result=workers[path]
        for name,artifact in result['archives'].items():archives['worker:'+cfg['run_id']+':'+name]=artifact
        worker_points[cfg['run_id']]=result['checkpoints']
        task_file=path.parent/'task.json'
        tasks[cfg['run_id']]={'runtime_commit':cfg['runtime_commit'],'worker_exit_code':result['exit_code'],
                            'task_id':json.loads(task_file.read_text())['task_id'] if task_file.exists() else None}
        prior=cfg.get('prior_seed_archive')
        if prior:
            parent=workers[Path(cfg['parent_worker_plan']).resolve()]
            assert parent['archives'][prior['name']]['sha256']==prior['sha256'],'Recovered archive producer SHA mismatch'
            recovered.append({**prior,'producer_sha_check_pending':False,'producer_sha_verified':True})
    for name,origin in plan['seed_result_origins'].items():
        path=Path(origin).resolve();result=workers[path];archives[name]=result['archives'][name]
        if path!=plan_path:
            archive=path.parent/'retrieved'/(name+'-results.tar.gz');target=dest/archive.name
            if not target.exists():shutil.copyfile(archive,target)
            assert sha256(target)==archives[name]['sha256'];unpack(target,dest/name)
        inherited={}
        lineage=path
        while True:
            for row in workers[lineage]['checkpoints']:
                if row['seed']==name and row['generation'] not in inherited:
                    inherited[row['generation']]=(lineage,row)
            parent=plans[lineage].get('parent_worker_plan')
            if not parent:break
            lineage=Path(parent).resolve()
        for generation,(producer,row) in sorted(inherited.items()):
            points.append({**row,'producer_run_id':plans[producer]['run_id']})
            if all_checkpoints and producer!=plan_path:
                source=producer.parent/'retrieved/checkpoints'/name/f"gen{generation:02d}.tar.gz"
                target=dest/'checkpoints'/name/source.name;target.parent.mkdir(parents=True,exist_ok=True)
                if not target.exists():shutil.copyfile(source,target)
                assert sha256(target)==row['sha256']
    complete=all(r['status'] in ('completed_15_generations','hard_budget_exhausted') for r in seeds.values())
    receipt={'stage':'1B','terminal':True,'status':'source_evolution_completed_across_workers' if complete else 'seed_infrastructure_incomplete',
        'exit_code':0 if complete else 1,'archives':archives,'checkpoints':points,'seeds':seeds,
        'native_workers':tasks,'all_worker_checkpoints':worker_points,
        'recovered_archive_checks':recovered,'actor_code_executed_on_mac':False}
    (dest/'collection_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');return receipt


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--all-checkpoints',action='store_true');args=parser.parse_args()
    print(json.dumps(collect(args.plan,args.all_checkpoints),indent=2))
