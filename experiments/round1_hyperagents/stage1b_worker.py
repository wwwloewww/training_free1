"""One Nebula CPU job, three isolated seed processes; no Stage1C entry point."""
from datetime import datetime,timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request
import re
import traceback

ROOT=Path.cwd();OUT=ROOT/'output';OUT.mkdir(exist_ok=True)
CONFIG=json.loads((ROOT/'private-stage1b.json').read_text())


def put(url,data,content_type='application/json'):
    for attempt in range(3):
        try:
            req=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':content_type})
            with urllib.request.urlopen(req,timeout=120):pass
            return
        except Exception:
            if attempt==2:raise
            time.sleep(attempt+1)


def upload_once(url,path):
    parsed=urllib.parse.urlsplit(url);assert parsed.scheme=='https'
    conn=http.client.HTTPSConnection(parsed.hostname,parsed.port or 443,timeout=180)
    conn.putrequest('PUT',parsed.path+'?'+parsed.query)
    conn.putheader('Content-Type','application/octet-stream');conn.putheader('Content-Length',str(path.stat().st_size));conn.endheaders()
    digest=hashlib.sha256()
    with path.open('rb') as file:
        while block:=file.read(1024**2):digest.update(block);conn.send(block)
    response=conn.getresponse();response.read();conn.close()
    assert response.status in (200,201),'Project archive upload failed'
    return digest.hexdigest()


def upload_file(url,path):
    for attempt in range(3):
        try:return upload_once(url,path)
        except Exception:
            if attempt==2:raise
            time.sleep(attempt+1)


def archive(folder,target):
    with tarfile.open(target,'w:gz',dereference=False) as tar:
        def keep(info):
            if '.git' in Path(info.name).parts or 'patch_check' in Path(info.name).parts:return None
            if not(info.isfile() or info.isdir()):raise ValueError('Special path must never enter an archive')
            return info
        tar.add(folder,arcname='output',filter=keep)


def restore_seed(name,record):
    target=ROOT/(name+'-original-seed.tar.gz');digest=hashlib.sha256()
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(record['get'],timeout=120) as response,target.open('wb') as file:
        while block:=response.read(1024**2):digest.update(block);file.write(block)
    assert digest.hexdigest()==record['sha256'],'Restored seed archive hash mismatch'
    folder=OUT/name;folder.mkdir()
    with tarfile.open(target) as tar:
        members=tar.getmembers();assert len(members)<=300000 and sum(m.size for m in members)<=16*1024**3
        for member in members:
            path=Path(member.name)
            assert not path.is_absolute() and '..' not in path.parts and path.parts[0]=='output'
            assert member.isfile() or member.isdir()
        tar.extractall(folder/'restore',filter='data')
    for path in (folder/'restore/output').iterdir():path.rename(folder/path.name)
    (folder/'restore/output').rmdir();(folder/'restore').rmdir()
    return {'sha256':digest.hexdigest(),'restored_files':sum(m.isfile() for m in members)}


def main():
    active_names=CONFIG.get('active_seed_names',list(CONFIG['seeds']))
    assert active_names and len(active_names)==len(set(active_names)) and set(active_names)<=set(CONFIG['seeds'])
    manifest=json.loads((ROOT/'source-manifest.json').read_text());summary={'stage':'1B','status':'initializing',
        'runtime_commit':manifest['runtime_commit'],
        'mode':'exact_response_replay_selftest' if CONFIG.get('replay_only') else 'source_evolution',
        'stage1c_started':False,'seeds':{},'actor_code_executed_on_mac':False,'checkpoints':{}};code=1;processes={};logs={};artifacts={}
    def seal_seed(name):
        if name in artifacts:return
        folder=OUT/name
        if folder.exists():
            target=ROOT/(name+'-results.tar.gz');archive(folder,target)
            digest=upload_file(CONFIG['seed_results_put'][name],target)
            artifacts[name]={'sha256':digest,'compressed_bytes':target.stat().st_size}
    def checkpoint(name):
        folder=OUT/name;request=folder/'checkpoint_request.json';ack=folder/'checkpoint_ack.json'
        if not request.exists():return
        generation=json.loads(request.read_text())['generation']
        if ack.exists() and json.loads(ack.read_text()).get('generation')==generation:return
        assert type(generation) is int and 0<=generation<=15
        target=ROOT/(name+f'-checkpoint-{generation:02d}.tar.gz');archive(folder,target)
        digest=upload_file(CONFIG['checkpoint_put'][name][generation],target)
        record={'generation':generation,'sha256':digest,'compressed_bytes':target.stat().st_size}
        summary['checkpoints'].setdefault(name,[]).append(record)
        temp=folder/'checkpoint_ack.tmp';temp.write_text(json.dumps(record));temp.replace(ack)
        target.unlink()
    try:
        assert CONFIG['stage']=='1B' and CONFIG['stage1c_authorized'] is False
        assert list(CONFIG['seeds'])==['s1','s2','s3']
        assert [c['seed'] for c in CONFIG['seeds'].values()]==[42,43,44]
        assert all(c['hard_token_budget']==80000000 for c in CONFIG['seeds'].values())
        put(CONFIG['status_put'],b'{"terminal":false,"stage":"1B","status":"cpu_setup_running"}')
        put(CONFIG['progress_put'],json.dumps(summary).encode())
        for name,expected in manifest['files'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==expected,name
        with (OUT/'setup.log').open('w') as log:
            subprocess.run([sys.executable,'rootless.py'],stdout=log,stderr=log,timeout=1200,check=True)
        setup=json.loads((ROOT/'cpu-setup-report.json').read_text());checks={r['label']:r for r in setup['records']}
        assert all(checks[n].get('exit_code')==0 for n in ('build_cpu_image','cpu_image_runtime','container_firewall'))
        if checks['cpu_image_runtime'].get('fallback')=='delegated_user_namespace':os.environ['TRAININGFREE_ENGINE_USERNS']='1'
        summary['setup']=setup
        summary['status']='cpu_container_selftest_running'
        put(CONFIG['progress_put'],json.dumps(summary).encode())
        sys.path.insert(0,str(ROOT/'runtime'))
        from stage1b_container_selftest import run
        summary['sandbox_selftest']=run(ROOT,CONFIG)
        # The negative test modifies a separate fixture tree, never the seed.
        for name,expected in manifest['files'].items():
            assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==expected,name
        if CONFIG.get('restore_seeds'):
            assert not CONFIG.get('replay_only')
            summary['restored_seed_archives']={name:restore_seed(name,record) for name,record in CONFIG['restore_seeds'].items()}
        summary['status']='transport_replay_selftest_running' if CONFIG.get('replay_only') else 'three_seed_evolution_running'
        put(CONFIG['status_put'],b'{"terminal":false,"stage":"1B"}')
        for name in active_names:
            log=(OUT/(name+'-driver.log')).open('w');logs[name]=log
            driver='stage1b_replay_driver.py' if CONFIG.get('replay_only') else 'stage1b_driver.py'
            processes[name]=subprocess.Popen([sys.executable,str(ROOT/'runtime'/driver),
                '--root',str(ROOT),'--name',name],cwd=ROOT,stdout=log,stderr=log)
        while any(p.poll() is None for p in processes.values()):
            for name in active_names:
                if processes[name].poll() is None:checkpoint(name)
                else:seal_seed(name)
                path=OUT/name/'seed_state.json'
                if path.exists():summary['seeds'][name]=json.loads(path.read_text())
            try:put(CONFIG['progress_put'],json.dumps(summary).encode())
            except Exception:summary['progress_upload_failures']=summary.get('progress_upload_failures',0)+1
            time.sleep(5)
        for name,proc in processes.items():
            path=OUT/name/'seed_state.json'
            summary['seeds'][name]=json.loads(path.read_text()) if path.exists() else {'status':'infrastructure_failed','driver_exit_code':proc.returncode}
        summary['status']='stage1b_replay_selftest_finished' if CONFIG.get('replay_only') else 'stage1b_seed_runs_finished'
        accepted=('replay_passed',) if CONFIG.get('replay_only') else ('completed_15_generations','hard_budget_exhausted')
        code=0 if all(s['status'] in accepted for s in summary['seeds'].values()) else 1
    except Exception as error:
        message=re.sub(r'https?://\S+','[redacted URL]',str(error))[:1000]
        summary.update(status='infrastructure_failed',error_type=type(error).__name__,error_message=message)
        (OUT/'worker_error.txt').write_text(re.sub(r'https?://\S+','[redacted URL]',traceback.format_exc()))
        # Never kill in-flight provider calls by killing the local coordinator.
        # CPU drivers are bounded and retain all question/admission artifacts.
        for proc in processes.values():
            if proc.poll() is None:proc.wait()
    finally:
        for file in logs.values():file.close()
        summary['finished_utc']=datetime.now(timezone.utc).isoformat()
        (OUT/'stage1b_summary.json').write_text(json.dumps(summary,indent=2))
        for name in active_names:
            seal_seed(name)
        # Small main archive contains setup, selftest and combined summaries.
        main_dir=ROOT/'main_artifacts';main_dir.mkdir()
        (main_dir/'stage1b_summary.json').write_text(json.dumps(summary,indent=2))
        for path in OUT.glob('*'):
            if path.is_file() and path.name in ('setup.log','worker_error.txt','s1-driver.log','s2-driver.log','s3-driver.log'):
                (main_dir/path.name).write_bytes(path.read_bytes())
        target=ROOT/'stage1b-main.tar.gz';archive(main_dir,target)
        digest=upload_file(CONFIG['results_put'],target)
        put(CONFIG['status_put'],json.dumps({'terminal':True,'stage':'1B','exit_code':code,
            'archive_sha256':digest,'seed_artifacts':artifacts,'status':summary['status']}).encode())
        print(json.dumps({'stage':'1B','status':summary['status'],'exit_code':code,
            'archive_sha256':digest,'seed_artifacts':artifacts}),flush=True)
    raise SystemExit(code)


if __name__=='__main__':main()
