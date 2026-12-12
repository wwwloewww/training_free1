"""Submit only the explicitly remaining delivery storage audit after stop-loss.

This cannot submit a test, benchmark, provider probe or evolution worker.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import time


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-dir',type=Path,required=True);args=parser.parse_args();run=args.run_dir
    root=Path(__file__).resolve().parents[3];work=root/'work/round2_verse/phase2b'
    stop=json.loads((work/'STOP_LOSS.json').read_text());plan=json.loads((run/'plan.json').read_text())
    if 'history_readonly_SHA_audit' not in stop['allowed_remaining_actions'] or plan['mode']!='history_readonly_delivery' or plan['new_experiment_or_test_run'] is not False:
        raise PermissionError('Only remaining history storage delivery work is authorized')
    if run.resolve().parent!=work.resolve() or not run.name.startswith('verse-phase2b-storage-history-'):raise PermissionError('Bound storage run path')
    worker=run/'bundle/worker.py';expected=hashlib.sha256(Path(__file__).with_name('history_storage_worker.py').read_bytes()).hexdigest()
    if hashlib.sha256(worker.read_bytes()).hexdigest()!=expected:raise PermissionError('Storage-only entry source mismatch')
    private=json.loads((run/'bundle/private-storage.json').read_text())
    if private['hard_token_budget']!=0 or private['model_calls_allowed'] is not False:raise PermissionError('No provider authority')
    if plan['cpu']!=12 or plan['gpu']!=0 or plan['memory_mb']!=24576:raise PermissionError('Frozen resource boundary')
    if (run/'task.json').exists() or (run/'submit.intent.json').exists():raise PermissionError('Never duplicate an uncertain submission')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    query=subprocess.run(['nebula-cli','queue','list','--project','nebula_trial'],env=env,capture_output=True,text=True,timeout=60)
    if query.returncode or 'nebula_dev' not in query.stdout:raise RuntimeError('Current CPU queue unavailable')
    (run/'resource-query.txt').write_text(query.stdout)
    (run/'submit.intent.json').write_text(json.dumps({'mode':plan['mode'],'new_experiment_or_test_run':False,'time':time.time()})+'\n')
    command=['nebula-cli','run','mdl','--nebula_project','nebula_trial','--queue','nebula_dev','--nebula_work_dir',str((run/'bundle').resolve()),
         '--worker_count','1','--worker_gpu','0','--worker_cpu','12','--worker_memory','24576','--algo_name','pytorch260',
         '--entry','worker.py','--job_name','trainingfree1-'+run.name,'--max_failover_times','0']
    result=subprocess.run(command,env=env,capture_output=True,text=True,timeout=240);(run/'submission.log').write_text(result.stdout+'\n'+result.stderr)
    clean=re.sub(r'\x1b\[[0-9;]*m','',result.stdout+'\n'+result.stderr);ids=list(dict.fromkeys(re.findall(r'\b[0-9a-f]{32}\b',clean)))
    if len(ids)==1:(run/'task.json').write_text(json.dumps({'task_id':ids[0],'run_id':run.name,'submitted_unix':time.time()})+'\n')
    print(json.dumps({'exit_code':result.returncode,'task_ids':ids,'mode':plan['mode'],'new_experiment_or_test_run':False}))


if __name__=='__main__':main()
