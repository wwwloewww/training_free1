"""Mac-only submission/status/full CLI archive verification for the diagnostic."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile
import time

def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=('submit','poll','collect'));ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();r=a.run_dir
    plan=json.loads((r/'plan.json').read_text());assert plan['model_calls_authorized'] is False and plan['gpu']==0
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    if a.action=='submit':
        assert not (r/'task.json').exists() and not (r/'submit.intent.json').exists()
        cfg=json.loads((r/'bundle/private-offline.json').read_text());assert cfg['model_calls_allowed'] is False and cfg['hard_token_budget']==0
        rows=[]
        for cmd in (['nebula-cli','queue','list','--project',plan['project']],['nebula-cli','queue','show_quota','--project',plan['project']],['nebula-cli','queue','jobs','--project',plan['project'],'--queue',plan['queue'],'--status','RUNNING,QUEUING']):
            cp=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=90);assert cp.returncode==0
            if cmd[2]=='list':assert plan['queue'] in cp.stdout
            rows.append({'query':cmd[1:],'unix':time.time(),'output':cp.stdout})
        f=r/'resource-queries.private.json';f.write_text(json.dumps(rows));f.chmod(0o600)
        (r/'submit.intent.json').write_text(json.dumps({'unix':time.time(),'model_calls':0,'new_scientific_run':False})+'\n')
        cmd=['nebula-cli','run','mdl','--nebula_project',plan['project'],'--queue',plan['queue'],'--nebula_work_dir',str((r/'bundle').resolve()),'--worker_count','1','--worker_gpu','0','--worker_cpu','12','--worker_memory','24576','--algo_name',plan['algo_name'],'--entry','worker.py','--job_name','trainingfree1-'+plan['run_id'],'--max_failover_times','0']
        cp=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=240);raw=cp.stdout+'\n'+cp.stderr;(r/'submission.log').write_text(raw)
        clean=re.sub(r'\x1b\[[0-9;]*m','',raw);ids=list(dict.fromkeys(re.findall(r'\b[0-9a-f]{32}\b',clean)))
        if len(ids)==1:(r/'task.json').write_text(json.dumps({'task_id':ids[0],'run_id':plan['run_id'],'submitted_unix':time.time()})+'\n')
        print(json.dumps({'exit_code':cp.returncode,'task_ids':ids,'model_calls':0}));return
    if a.action=='poll':
        cp=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+plan['bucket']+'/'+plan['status_key'],'--connect-timeout','10','--read-timeout','30'],env=env,capture_output=True,text=True,timeout=60)
        if cp.returncode==0:
            status,_=json.JSONDecoder().raw_decode(cp.stdout.lstrip());(r/'latest-status.json').write_text(json.dumps(status,indent=2)+'\n');print(json.dumps(status))
        else:print(json.dumps({'status':'OSS_status_not_available','exit_code':cp.returncode}))
        task=json.loads((r/'task.json').read_text());cp=subprocess.run(['nebula-cli','task','get',task['task_id']],env=env,capture_output=True,text=True,timeout=75);clean=re.sub(r'\x1b\[[0-9;]*m','',cp.stdout);m=re.search(r'^\s*Status\s+(\S+)',clean,re.MULTILINE)
        v={'task_id':task['task_id'],'status':m.group(1) if m else 'unavailable','exit_code':cp.returncode,'checked_unix':time.time()};(r/'platform-check.json').write_text(json.dumps(v,indent=2)+'\n');print(json.dumps(v));return
    status=json.loads((r/'latest-status.json').read_text());assert status['terminal']
    target=r/'readback.tar.gz';cp=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+plan['bucket']+'/'+plan['results_key'],str(target),'-f','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=240);assert cp.returncode==0
    raw=target.read_bytes();sha=hashlib.sha256(raw).hexdigest();assert sha==status['artifact']['sha256'] and len(raw)==status['artifact']['bytes']
    observed={};declared=None;selected={}
    with tarfile.open(target,'r|gz') as archive:
        for m in archive:
            assert m.isfile() and m.name.startswith('output/') and '..' not in Path(m.name).parts and m.name not in observed
            data=archive.extractfile(m).read()
            if m.name=='output/ARCHIVE_SHA256.json':declared=json.loads(data);continue
            observed[m.name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'file'}
            if m.name.endswith(('.json','.jsonl')):selected[m.name]=data
    assert declared==observed and len(observed)==status['artifact']['members']
    (r/'verified_members.json').write_text(json.dumps(observed,indent=2)+'\n')
    for name,data in selected.items():
        f=r/'verified_metadata'/Path(name).relative_to('output');f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(data)
    receipt={'object_key':plan['results_key'],'sha256':sha,'bytes':len(raw),'members':len(observed),'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True,'local_archive_deleted':True,'checked_unix':time.time()}
    target.unlink();(r/'cli_verified_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))

if __name__=='__main__':main()
