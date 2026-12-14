"""Submit one gated Stage1 CPU task; never reads a model credential."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import time
from .gate_policy import authorize_provider


def main():
    raise PermissionError("Rev8 forbids new provider probes; use finalize_carry")
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();r=a.run_dir
    root=Path(__file__).resolve().parents[3];work=root/'work/round2_verse/phase2b_rev8_resume';assert not (work/'STOP_LOSS.json').exists()
    plan=json.loads((r/'plan.json').read_text());assert plan['mode']=='phase2b_rev8_resume_provider_probes' and plan['cpu']==12 and plan['gpu']==0 and plan['memory_mb']==24576
    gate=r/'bundle/gates/2B-0.json';authorize_provider(r/'bundle/phase2b_rev8_resume/config.json','2B-1',{'2B-0':gate},{'2B-0':plan['prior_gate_sha256']})
    for name,sha in plan['source_manifest']['files'].items():
        raw=(r/'bundle'/name).read_bytes();assert hashlib.sha256(raw).hexdigest()==sha
        if name.endswith('.py'):ast.parse(raw)
    assert (r/'bundle/worker.py').read_text()=='from phase2b_rev8_resume.provider_worker import main\nraise SystemExit(main())\n'
    assert not (r/'task.json').exists() and not (r/'submit.intent.json').exists()
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    queries=[]
    for cmd in [['nebula-cli','queue','list','--project',plan['project']],['nebula-cli','queue','show_quota','--project',plan['project']],['nebula-cli','queue','jobs','--project',plan['project'],'--queue',plan['queue'],'--status','RUNNING,QUEUING']]:
        cp=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=90);assert cp.returncode==0;queries.append({'query':cmd[1:],'time':time.time(),'output':cp.stdout})
    p=r/'resource-query.private.json';p.write_text(json.dumps(queries));p.chmod(0o600)
    (r/'submit.intent.json').write_text(json.dumps({'time':time.time(),'stage':'2B-1','prior_gate_SHA':plan['prior_gate_sha256'],'cpu':12,'gpu':0,'credential_read':False})+'\n')
    cp=subprocess.run(['nebula-cli','run','mdl','--nebula_project',plan['project'],'--queue',plan['queue'],'--nebula_work_dir',str((r/'bundle').resolve()),'--worker_count','1','--worker_gpu','0','--worker_cpu','12','--worker_memory','24576','--algo_name','pytorch260','--entry','worker.py','--job_name','trainingfree1-'+plan['run_id'],'--max_failover_times','0'],env=env,capture_output=True,text=True,timeout=240)
    (r/'submission.log').write_text(cp.stdout+'\n'+cp.stderr);clean=re.sub(r'\x1b\[[0-9;]*m','',cp.stdout+'\n'+cp.stderr);ids=list(dict.fromkeys(re.findall(r'\b[0-9a-f]{32}\b',clean)))
    if len(ids)==1:(r/'task.json').write_text(json.dumps({'task_id':ids[0],'run_id':plan['run_id'],'submitted_unix':time.time()})+'\n')
    print(json.dumps({'submit_exit_code':cp.returncode,'task_ids':ids,'credentials_in_bundle':False}))


if __name__=='__main__':main()
