"""Nebula 12 CPU / GPU0: setup -> fail-closed 300s gate -> staggered seeds.

Frozen runtime files are never edited after submission. Every generation waits
for independent OSS CLI SHA acknowledgement before another generation spends.
"""
from datetime import datetime,timezone
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import urllib.request
import urllib.error
import io

ROOT=Path.cwd();OUT=ROOT/'output'

def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        while b:=f.read(1024**2):h.update(b)
    return h.hexdigest()


def put(url,data):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for attempt in range(3):
        try:
            req=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':'application/json'})
            with opener.open(req,timeout=90):pass
            return
        except Exception:
            if attempt==2:raise
            time.sleep(attempt+1)


def upload(url,path):
    parsed=urllib.parse.urlsplit(url)
    for attempt in range(3):
        try:
            conn=http.client.HTTPSConnection(parsed.hostname,parsed.port or 443,timeout=180)
            conn.putrequest('PUT',parsed.path+'?'+parsed.query);conn.putheader('Content-Type','application/octet-stream')
            conn.putheader('Content-Length',str(path.stat().st_size));conn.endheaders()
            with path.open('rb') as f:
                while b:=f.read(1024**2):conn.send(b)
            response=conn.getresponse();response.read();conn.close();assert response.status in (200,201)
            return {'sha256':sha(path),'bytes':path.stat().st_size}
        except Exception:
            if attempt==2:raise
            time.sleep(attempt+1)


def archive(folder,target):
    manifest={}
    with tarfile.open(target,'w:gz',dereference=False) as t:
        for p in sorted(folder.rglob('*')):
            relative=p.relative_to(folder)
            if '.git' in relative.parts or 'patch_check' in relative.parts or p.name.endswith('.tmp'):continue
            if p.is_dir():continue
            assert p.is_file() and not p.is_symlink(),'Unsafe archive member'
            name='output/'+relative.as_posix();manifest[name]={'sha256':sha(p),'bytes':p.stat().st_size}
            t.add(p,arcname=name,recursive=False)
        data=json.dumps(manifest,indent=2).encode();m=tarfile.TarInfo('output/ARCHIVE_SHA256.json');m.size=len(data);t.addfile(m,io.BytesIO(data))
    return len(manifest)


def main():
    assert sys.platform=='linux','Mac execution forbidden'
    config=json.loads((ROOT/'private-stage1b.json').read_text());assert config['phase']=='1B-v2'
    assert config['remote_run_authorized'] is True and config['model_calls_allowed'] is True
    assert config['stage1c_authorized'] is False and config['verse_remote_api_authorized'] is False
    assert config['same_role_model_prefix_compatibility'] is True and config['legacy_model_prefix_compatibility'] is False
    api=(config['api_material']['base_url'],config['api_material']['key'])
    del config['api_material']
    private=ROOT/'private-stage1b.json';private.write_text(json.dumps(config));private.chmod(0o600)
    OUT.mkdir();summary={'stage':'1B-v2','status':'setup','stage1c_started':False,'verse_started':False,
        'model_execution_on_mac':False,'seeds':{},'checkpoints':{},'started_utc':datetime.now(timezone.utc).isoformat()}
    processes={};logs={};host=None;exit_code=1;sealed={};sequence=0;last_snapshot=0;checkpointed=set()
    def publish():
        if host:summary['accounting']=host.summary()
        put(config['progress_put'],json.dumps(summary).encode())
    def snapshot(label):
        nonlocal sequence,last_snapshot
        assert sequence<len(config['coordinator_snapshots'])
        directory=ROOT/('coord-snapshot-'+str(sequence));host.snapshot(directory)
        target=ROOT/('coord-snapshot-'+str(sequence)+'.tar.gz');members=archive(directory,target)
        record={**upload(config['coordinator_snapshots'][sequence]['put'],target),'sequence':sequence,'members':members,'label':label}
        summary['latest_coordinator_snapshot']=record;sequence+=1;last_snapshot=time.monotonic()
        shutil.rmtree(directory)
        # Retain the compressed copy until OSS CLI verification or terminal cleanup.
        return record
    def checkpoint(name):
        folder=OUT/name;request=folder/'checkpoint_request.json'
        if not request.exists():return
        generation=json.loads(request.read_text())['generation'];identity=(name,generation)
        if identity in checkpointed:return
        assert type(generation) is int and 0<=generation<=15
        target=ROOT/(name+f'-checkpoint-{generation:02d}.tar.gz');members=archive(folder,target)
        record={'generation':generation,**upload(config['checkpoint_put'][name][generation],target),'members':members}
        coordinator=snapshot(name+'-g'+str(generation));record['coordinator_snapshot']=coordinator
        summary['checkpoints'].setdefault(name,[]).append(record);summary['awaiting_cli_verification']={'name':name,**record};publish()
        deadline=time.monotonic()+900;opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));verified=False
        while time.monotonic()<deadline:
            try:
                with opener.open(config['checkpoint_ack_get'][name][generation],timeout=20) as response:ack=json.load(response)
                assert ack['generation']==generation and ack['sha256']==record['sha256']
                assert ack['coordinator_sha256']==coordinator['sha256'] and ack['oss_cli_full_readback_verified'] is True
                verified=True;break
            except urllib.error.HTTPError as error:
                if error.code!=404:raise
            time.sleep(2)
        assert verified,'OSS CLI acknowledgement missing; must not continue spending'
        tmp=folder/'checkpoint_ack.tmp';tmp.write_text(json.dumps(record));tmp.replace(folder/'checkpoint_ack.json')
        checkpointed.add(identity);summary.pop('awaiting_cli_verification',None)
        target.unlink()
        # This particular coordinator snapshot was also fully verified by CLI.
        (ROOT/('coord-snapshot-'+str(coordinator['sequence'])+'.tar.gz')).unlink()
    def seal_seed(name):
        if name in sealed:return
        folder=OUT/name
        if folder.exists():
            target=ROOT/(name+'-results.tar.gz');members=archive(folder,target)
            sealed[name]={**upload(config['seed_results_put'][name],target),'members':members}
    try:
        manifest=json.loads((ROOT/'source-manifest.json').read_text());summary['runtime_commit']=manifest['runtime_commit'];summary['runtime_files_sha256']=manifest['files']
        for name,h in manifest['files'].items():assert sha(ROOT/name)==h,name
        publish()
        with (OUT/'setup.log').open('w') as log:
            subprocess.run([sys.executable,'rootless.py'],stdout=log,stderr=log,timeout=1200,check=True)
        setup=json.loads((ROOT/'cpu-setup-report.json').read_text());checks={r['label']:r for r in setup['records']}
        assert all(checks[n].get('exit_code')==0 for n in ('build_cpu_image','cpu_image_runtime','container_firewall'))
        if checks['cpu_image_runtime'].get('fallback')=='delegated_user_namespace':os.environ['TRAININGFREE_ENGINE_USERNS']='1'
        summary['setup']=setup
        for name,h in manifest['files'].items():assert sha(ROOT/name)==h,name
        sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'runtime'))
        from stage1bv2_host import Host
        host=Host(ROOT/'coordinator',config,api);api=None
        summary['status']='five_minute_real_container_gate';publish()
        from stage1bv2_gate import run
        summary['gate']=run(ROOT,config,host)
        snapshot('gate-finished');publish()
        if not summary['gate']['passed']:
            summary['status']='gate_failed_formal_seeds_not_started';return 1
        for name,cfg in config['seeds'].items():cfg.update(coordinator_url=host.url,coordinator_capability=host.capability)
        private.write_text(json.dumps(config));private.chmod(0o600)
        summary['status']='formal_three_seed_evolution';summary['seed_start_monotonic_seconds']={};publish()
        for name in ('s1','s2','s3'):
            if processes:time.sleep(25)
            log=(OUT/(name+'-driver.log')).open('w');logs[name]=log
            processes[name]=subprocess.Popen([sys.executable,str(ROOT/'runtime/stage1bv2_profile.py'),'--root',str(ROOT),'--name',name],cwd=ROOT,stdout=log,stderr=log)
            summary['seed_start_monotonic_seconds'][name]=time.monotonic();publish()
        while any(p.poll() is None for p in processes.values()):
            for name,p in processes.items():
                if p.poll() is None:checkpoint(name)
                else:seal_seed(name)
                path=OUT/name/'seed_state.json'
                if path.exists():summary['seeds'][name]=json.loads(path.read_text())
            if time.monotonic()-last_snapshot>=120:snapshot('periodic')
            publish();time.sleep(5)
        for name,p in processes.items():
            summary['seeds'][name]=json.loads((OUT/name/'seed_state.json').read_text())
            seal_seed(name)
        summary['status']='formal_three_seeds_terminal'
        exit_code=0 if all(s['status'] in ('completed_15_generations','hard_budget_exhausted') for s in summary['seeds'].values()) else 1
    except Exception as error:
        summary.update(status='infrastructure_failed',error_type=type(error).__name__,error_message=re.sub(r'https?://\S+','[redacted URL]',str(error))[:500])
        # Never kill an in-flight model request or reset an uncertain ledger.
        for p in processes.values():
            if p.poll() is None:p.wait()
    finally:
        for log in logs.values():log.close()
        for name in processes:seal_seed(name)
        if host:
            host.close();summary['accounting']=host.summary();snapshot('final-all-provider-threads-drained')
        summary['seed_artifacts']=sealed;summary['exit_code']=exit_code
        summary['finished_utc']=datetime.now(timezone.utc).isoformat()
        (OUT/'stage1bv2_summary.json').write_text(json.dumps(summary,indent=2))
        # Only small setup/gate files in the main archive; scientific seed data are separate.
        main_dir=ROOT/'main_artifacts';main_dir.mkdir()
        for p in OUT.iterdir():
            if p.is_file():shutil.copyfile(p,main_dir/p.name)
        if (OUT/'gate').exists():shutil.copytree(OUT/'gate',main_dir/'gate',ignore=shutil.ignore_patterns('workspace','history','input','proxy','*.sock'))
        target=ROOT/'main-results.tar.gz';members=archive(main_dir,target)
        main_record={**upload(config['results_put'],target),'members':members}
        put(config['progress_put'],json.dumps(summary).encode())
        put(config['status_put'],json.dumps({'terminal':True,'stage':'1B-v2','exit_code':exit_code,'status':summary['status'],
            'main_artifact':main_record,'seed_artifacts':sealed,'coordinator_snapshot':summary.get('latest_coordinator_snapshot')}).encode())
        print(json.dumps({'status':summary['status'],'exit_code':exit_code,'gate_passed':summary.get('gate',{}).get('passed',False)}),flush=True)
    return exit_code


if __name__=='__main__':raise SystemExit(main())
