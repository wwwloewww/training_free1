"""Zero-token CPU-only ledger/policy worker, complete OSS evidence at exit."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import sys
import time
import urllib.request

def main():
    assert sys.platform=='linux'
    root=Path.cwd();out=root/'output';out.mkdir()
    private=json.loads((root/'private-offline.json').read_text());assert private['model_calls_allowed'] is False and private['hard_token_budget']==0
    assert not any(k in os.environ for k in ('DASHSCOPE_API_KEY','OPENAI_API_KEY','ANTHROPIC_API_KEY','AWS_SECRET_ACCESS_KEY'))
    state={'status':'running_zero_token_policy_preflight','model_api_calls':0,'api_tokens':0,'model_key_read':False,'started_unix':time.time()};code=1
    def put(url,data,ctype):
        request=urllib.request.Request(url,data=data,method='PUT',headers={'Content-Type':ctype})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=180) as response:assert response.status in (200,201)
    def status():put(private['status_put'],json.dumps({**state,'heartbeat_unix':time.time()}).encode(),'application/json')
    try:
        manifest=json.loads((root/'source-manifest.json').read_text());snapshot=out/'reviewed-source-snapshot';snapshot.mkdir()
        for name,digest in manifest['files'].items():
            data=(root/name).read_bytes();assert hashlib.sha256(data).hexdigest()==digest
            f=snapshot/name;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(data)
        shutil.copyfile(root/'source-manifest.json',snapshot/'source-manifest.json');status()
        from .approved_policy_preflight import main as test
        test();state['policy_preflight']=json.loads((out/'approved_budget_preflight.json').read_text());code=0
    except BaseException as error:
        state.update(error_type=type(error).__name__,error_message=re.sub(r'https?://\S+','[redacted URL]',str(error))[:350])
    finally:
        state.update(status='completed' if code==0 else 'failed',exit_code=code,finished_unix=time.time())
        (out/'worker_summary.json').write_text(json.dumps(state,indent=2)+'\n')
        from evidence import pack
        data,record=pack(out);put(private['results_put'],data,'application/octet-stream');del data
        state.update(artifact=record,terminal=True);status();print(json.dumps({'status':state['status'],'exit_code':code,'model_api_calls':0,'artifact':record}),flush=True)
    return code

if __name__=='__main__':raise SystemExit(main())
