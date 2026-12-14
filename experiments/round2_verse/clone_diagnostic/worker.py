"""Bounded Nebula CPU-only diagnostic, with end archive and live OSS status."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

ROOT=Path.cwd();OUT=ROOT/'output'

def put(url,data,ctype):
    req=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':ctype})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=90) as response:assert response.status in (200,201)

def main():
    assert sys.platform=='linux' and os.geteuid()==0
    cfg=json.loads((ROOT/'private-offline.json').read_text())
    assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget']==0
    assert not any(k in os.environ for k in ('DASHSCOPE_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY','AWS_SECRET_ACCESS_KEY'))
    OUT.mkdir(exist_ok=True);state={'status':'starting','model_api_calls':0,'api_tokens':0,'model_credentials_read':False,'started_unix':time.time()};exit_code=1
    def status():
        state['heartbeat_unix']=time.time()
        put(cfg['status_put'],json.dumps(state).encode(),'application/json')
    try:
        manifest=json.loads((ROOT/'source-manifest.json').read_text())
        for name,sha in manifest['files'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==sha
        (OUT/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        for script,timeout in [('setup_rootless.py',1500),('diagnose.py',1800)]:
            state['status']='running_'+script.removesuffix('.py');status()
            with (OUT/(script+'.log')).open('w') as log:
                proc=subprocess.Popen([sys.executable,'-B',script],stdout=log,stderr=log)
                deadline=time.monotonic()+timeout
                while proc.poll() is None:
                    if time.monotonic()>deadline:
                        proc.terminate();proc.wait(timeout=30);raise TimeoutError(script+' bounded wall limit')
                    progress=OUT/('diagnostic_progress.json' if script=='diagnose.py' else 'setup_progress.json')
                    if progress.exists():state['progress']=json.loads(progress.read_text())
                    status();time.sleep(5)
                if proc.returncode:raise RuntimeError(script+' failed; archived diagnostic retains cause')
        state['diagnosis']=json.loads((OUT/'diagnostic_result.json').read_text());exit_code=0
    except BaseException as e:
        state.update(error_type=type(e).__name__,error_message=re.sub(r'https?://\S+','[redacted URL]',str(e))[:350])
    finally:
        if (ROOT/'engine-namespace.json').exists():
            from engine_ns import stop
            stop(ROOT)
        state.update(status='completed' if exit_code==0 else 'failed',exit_code=exit_code,finished_unix=time.time())
        (OUT/'worker_summary.json').write_text(json.dumps(state,indent=2)+'\n')
        from evidence import pack
        payload,record=pack(OUT)
        put(cfg['results_put'],payload,'application/octet-stream');del payload
        state.update(artifact=record,terminal=True);status()
        print(json.dumps({'status':state['status'],'exit_code':exit_code,'artifact':record,'model_api_calls':0}),flush=True)
    return exit_code

if __name__=='__main__':raise SystemExit(main())
