"""Submit exactly one authorized CPU/offline preflight bundle; no model keys."""
from pathlib import Path
import argparse
import json
import os
import re
import subprocess
import time


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();r=a.run_dir;plan=json.loads((r/'plan.json').read_text())
    if (Path(__file__).resolve().parents[3]/'work/round2_verse/phase2b_rev8_resume/STOP_LOSS.json').exists():raise PermissionError('Phase2B gate failed: scheduling is stopped pending explicit human review')
    published=Path(__file__).resolve().parents[3]/'results/round2_verse/phase2b_rev8_resume/phase2b_acceptance.json'
    if published.exists() and json.loads(published.read_text()).get('status')=='failed':raise PermissionError('Published acceptance failure blocks new scheduling')
    assert plan['cpu']==12 and plan['gpu']==0 and plan['project']=='nebula_trial' and plan['queue']=='nebula_dev'
    config=json.loads((r/'bundle/private-offline.json').read_text());assert config['hard_token_budget']==0 and config['model_calls_allowed'] is False
    assert not (r/'task.json').exists() and not (r/'submit.intent.json').exists(),'Never resubmit an uncertain task'
    from .static_preflight import check
    checked=check(r/'bundle/phase2b_rev8_resume',r/'bundle')
    (r/'static-preflight-submission.json').write_text(json.dumps(checked,indent=2)+'\n')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    q=subprocess.run(['nebula-cli','queue','list','--project',plan['project']],env=env,capture_output=True,text=True,timeout=60)
    assert q.returncode==0 and plan['queue'] in q.stdout
    (r/'resource-query.txt').write_text(q.stdout)
    queries=[]
    for cmd in (['nebula-cli','queue','show_quota','--project',plan['project']],['nebula-cli','queue','jobs','--project',plan['project'],'--queue',plan['queue'],'--status','RUNNING,QUEUING']):
        cp=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=90)
        if cp.returncode:raise RuntimeError('Live resource query failed before any submission')
        queries.append({'query':cmd[1:],'time':time.time(),'output':cp.stdout})
    rp=r/'pre-submit-resources.private.json';rp.write_text(json.dumps(queries));rp.chmod(0o600)
    (r/'resource-precheck-summary.json').write_text(json.dumps({'project':plan['project'],'queue':plan['queue'],'cpu':12,'gpu':0,'memory_MB':24576,'live_quota_and_running_jobs_queried':True,'time':time.time()})+'\n')
    (r/'submit.intent.json').write_text(json.dumps({'created_unix':time.time(),'cpu':12,'gpu':0,'mode':plan['mode'],'api_calls_authorized':False})+'\n')
    cmd=['nebula-cli','run','mdl','--nebula_project',plan['project'],'--queue',plan['queue'],'--nebula_work_dir',str((r/'bundle').resolve()),'--worker_count','1','--worker_gpu','0','--worker_cpu','12','--worker_memory','24576','--algo_name','pytorch260','--entry','worker.py','--job_name','trainingfree1-'+plan['run_id'],'--max_failover_times','0']
    q=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=240);(r/'submission.log').write_text(q.stdout+'\n'+q.stderr)
    clean=re.sub(r'\x1b\[[0-9;]*m','',q.stdout+'\n'+q.stderr);ids=list(dict.fromkeys(re.findall(r'\b[0-9a-f]{32}\b',clean)))
    if len(ids)==1:(r/'task.json').write_text(json.dumps({'task_id':ids[0],'run_id':plan['run_id'],'submitted_unix':time.time()})+'\n')
    print(json.dumps({'submit_exit_code':q.returncode,'task_ids':ids,'api_credentials_copied':False}))

if __name__=='__main__':main()
