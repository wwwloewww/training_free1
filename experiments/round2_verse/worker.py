"""Nebula offline worker: bounded setup/census or reviewed offline tests only.

There are no API credentials in this bundle. Role sandbox tests use network=none;
all model transport tests terminate at a synthetic loopback fixture. Scientific
result data go only to exact, short-lived project OSS capabilities.
"""
from pathlib import Path
import hashlib
import http.client
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request

ROOT=Path.cwd();OUT=ROOT/'output'

def put(url,data,ctype):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':ctype})
    with opener.open(req,timeout=180) as response:assert response.status in (200,201)

def main():
    assert sys.platform=='linux','Mac execution forbidden'
    config=json.loads((ROOT/'private-offline.json').read_text())
    assert config['model_calls_allowed'] is False and config['hard_token_budget']==0
    assert config['stage1c_authorized'] is False and config['verse_remote_api_authorized'] is False
    assert not any(k in os.environ for k in ('DASHSCOPE_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY','AWS_SECRET_ACCESS_KEY'))
    OUT.mkdir(exist_ok=True);summary={'phase':'VERSE Phase2A offline preflight','started_unix':time.time(),'mode':config['mode'],'model_api_calls':0,'api_tokens':0,'evolution_started':False,'stage1c_started':False,'verse_model_run_started':False}
    exit_code=1
    def status():
        summary['heartbeat_unix']=time.time()
        put(config['status_put'],json.dumps(summary).encode(),'application/json')
    def run_logged(script,logname,limit,progress_name):
        with (OUT/logname).open('w') as log:
            process=subprocess.Popen([sys.executable,script],stdout=log,stderr=log)
            deadline=time.monotonic()+limit
            while process.poll() is None:
                if time.monotonic()>deadline:
                    process.terminate();process.wait();raise TimeoutError('Bounded '+script+' wall limit')
                path=OUT/progress_name
                if path.exists():
                    try:summary['offline_progress']=json.loads(path.read_text())
                    except ValueError:pass
                status();time.sleep(5)
            if process.returncode:raise RuntimeError(script+' failed; inspect protected offline log')

    try:
        manifest=json.loads((ROOT/'source-manifest.json').read_text())
        for name,digest in manifest['files'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
        summary['status']='running_offline_census' if config['mode']=='census' else 'running_offline_tests';status()
        if config['mode']=='census':
            with (OUT/'census.log').open('w') as log:
                subprocess.run([sys.executable,'census.py'],stdout=log,stderr=log,check=True,timeout=1500)
            summary['artifact_census_completed']=True
        elif config['mode']=='assets':
            with (OUT/'assets.log').open('w') as log:
                process=subprocess.Popen([sys.executable,'asset_discovery.py'],stdout=log,stderr=log)
                deadline=time.monotonic()+5400
                while process.poll() is None:
                    if time.monotonic()>deadline:process.terminate();process.wait();raise TimeoutError('Asset discovery wall limit')
                    progress=OUT/'asset_progress.json'
                    if progress.exists():
                        try:summary['asset_progress']=json.loads(progress.read_text())
                        except ValueError:pass
                    status();time.sleep(10)
                if process.returncode:raise RuntimeError('Offline asset discovery failed; inspect bounded log')
            summary['artifact_discovery_completed']=True
        else:
            run_logged('setup_rootless.py','setup.log',1500,'setup_progress.json')
            if config['mode']=='compat':
                with (OUT/'compat.log').open('w') as log:
                    process=subprocess.Popen([sys.executable,'compat_driver.py'],stdout=log,stderr=log)
                    deadline=time.monotonic()+24*3600
                    while process.poll() is None:
                        if time.monotonic()>deadline:process.terminate();process.wait();raise TimeoutError('Compatibility preflight wall limit')
                        path=OUT/'compat_progress.json'
                        if path.exists():
                            try:summary['compat_progress']=json.loads(path.read_text())
                            except ValueError:pass
                        status();time.sleep(5)
                    if process.returncode:raise RuntimeError('Official task qualification failed; inspect protected log')
                summary['official_task_qualification_completed']=True
            else:
                run_logged('remote_tests.py','tests.log',3600,'tests_progress.json')
                summary['offline_tests_completed']=True
        summary['status']='completed';exit_code=0
    except Exception as e:
        summary.update(status='failed',error_type=type(e).__name__,error_message=re.sub(r'https?://\S+','[redacted URL]',str(e))[:400])
    finally:
        if (ROOT/'engine-namespace.json').exists():
            try:
                from engine_ns import stop
                setup_evidence=OUT/'rootless_setup_evidence.json'
                before=hashlib.sha256(setup_evidence.read_bytes()).hexdigest() if setup_evidence.exists() else None
                stop(ROOT)
                time.sleep(0.25)
                assert before==(hashlib.sha256(setup_evidence.read_bytes()).hexdigest() if setup_evidence.exists() else None),'Namespace cleanup changed setup evidence'
                summary['namespace_cleanup_preserved_evidence']=True
            except Exception as error:
                summary.update(namespace_cleanup_failed=True,cleanup_error_type=type(error).__name__,status='failed')
                exit_code=1
        summary.update(exit_code=exit_code,finished_unix=time.time(),status='finalizing_offline_archive');status();summary['status']='completed' if exit_code==0 else 'failed'
        summary_bytes=(json.dumps(summary,indent=2)+'\n').encode()
        try:(OUT/'worker_summary.json').write_bytes(summary_bytes)
        except OSError as error:
            if error.errno not in (28,122):raise
            summary['scratch_quota_exhausted_before_archive']=True
            summary_bytes=(json.dumps(summary,indent=2)+'\n').encode()
        from evidence import pack
        payload,record=pack(OUT,overrides={'worker_summary.json':summary_bytes})
        put(config['results_put'],payload,'application/octet-stream');del payload
        summary['artifact']=record;summary['terminal']=True;summary['status']='completed' if exit_code==0 else 'failed';status();print(json.dumps(summary),flush=True)
    return exit_code

if __name__=='__main__':raise SystemExit(main())
