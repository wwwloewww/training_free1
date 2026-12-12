"""Mac storage-only status / independent whole-OCI CLI verification.

Never imports VERSE, actor/model code, a benchmark or a model credential reader.
"""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
import argparse
import json
import os
import subprocess
import re
import time
from infra.oss import bucket,BUCKET,PREFIX


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-dir',type=Path,required=True);args=parser.parse_args();r=args.run_dir
    plan=json.loads((r/'plan.json').read_text());assert plan['bucket']==BUCKET and plan['status_key'].startswith(PREFIX+'round2_verse/phase2b/')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    def check_platform(terminal=False):
        path=r/'platform-check.json';previous=json.loads(path.read_text()) if path.exists() else {}
        if not (r/'task.json').exists() or not (time.time()-previous.get('checked_unix',0)>60 or terminal):return
        task=json.loads((r/'task.json').read_text());check=subprocess.run(['nebula-cli','task','get',task['task_id']],env=env,capture_output=True,text=True,timeout=75)
        clean=re.sub(r'\x1b\[[0-9;]*m','',check.stdout);match=re.search(r'^\s*Status\s+(\S+)',clean,re.MULTILINE)
        info={'task_id':task['task_id'],'checked_unix':time.time(),'cli_exit_code':check.returncode,'platform_status':match.group(1) if match else 'unavailable'}
        path.write_text(json.dumps(info,indent=2)+'\n')
        print(json.dumps({**info,'business_status_stale':not terminal and info['platform_status'] in ('FAILED','SUCCESS','STOPPED','CANCELED','CANCELLED')}),flush=True)
    cp=subprocess.run(['/usr/local/bin/ossutil','cat','oss://'+BUCKET+'/'+plan['status_key'],'--connect-timeout','10','--read-timeout','30'],env=env,capture_output=True,text=True,timeout=75)
    if cp.returncode:
        print(json.dumps({'run':plan['run_id'],'status':'status_read_unavailable','cli_exit_code':cp.returncode}),flush=True);check_platform();return
    status,end=json.JSONDecoder().raw_decode(cp.stdout.lstrip());(r/'latest-status.json').write_text(json.dumps(status,indent=2)+'\n')
    print(json.dumps(status),flush=True)
    check_platform(bool(status.get('terminal')))

    if status.get('terminal'):return
    acquisition=status.get('compat_progress',{}).get('source_image_acquire_request')
    if acquisition:
        # Never let long public downloads occupy all status/independent-image
        # verification slots. A global per-image intent inside the helper also
        # prevents duplicate transfers across prefetch and worker demand.
        case_id=acquisition['case_id'];assert re.fullmatch('[0-9a-f]{24}',case_id)
        intent=r/('public-source-helper-'+case_id+'.json')
        try:fd=os.open(intent,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:return
        with (r/('public-source-helper-'+case_id+'.log')).open('w') as log:
            process=subprocess.Popen([__import__('sys').executable,str(Path(__file__).with_name('acquire_public_inputs.py')),'--run-dir',str(r),'--case-id',case_id,'--workers','1'],env=os.environ.copy(),stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
        with os.fdopen(fd,'w') as handle:json.dump({'pid':process.pid,'started_unix':time.time(),'case_id':case_id,'storage_only':True,'model_api_calls':0,'api_tokens':0},handle)
        print(json.dumps({'public_source_helper_started':case_id,'storage_only':True}),flush=True)
        return
    request=status.get('compat_progress',{}).get('image_verify_request')
    if request:
        failure_path=r/('image-cli-failed-'+request['case_id']+'.json')
        if failure_path.exists():
            print(json.dumps({'case_id':request['case_id'],'prior_identity_verification_failed':True,'repeated_image_download_skipped':True}));return
        private=json.loads((r/'bundle/private-offline.json').read_text());cap=private['image_capabilities'][request['case_id']]
        assert request['object_suffix']==cap['image_suffix'] and cap['receipt_suffix'].startswith(plan['prefix'].removeprefix(PREFIX)+'images/')
        receipt_path=r/('image-cli-'+request['case_id']+'.json')
        if receipt_path.exists():receipt=json.loads(receipt_path.read_text());assert receipt['outer_sha256']==request['sha256']
        else:
            from experiments.round2_verse.verify_oci import verify,ImageIdentityMismatch
            print(json.dumps({'verifying_official_task_oci_via_cli':request['case_id'],'bytes':request['bytes']}),flush=True)
            try:receipt=verify(BUCKET,PREFIX+request['object_suffix'],request['sha256'],request['bytes'],request['image_id'])
            except ImageIdentityMismatch as error:
                failure={**error.receipt,'verification_failed':True,'reason':'image_configuration_identity_changed_by_archive_format_conversion'}
                (r/('image-cli-failed-'+request['case_id']+'.json')).write_text(json.dumps(failure,indent=2)+'\n')
                bucket().put_object(PREFIX+cap['receipt_suffix'],json.dumps(failure).encode())
                print(json.dumps({'image_identity_verification_failed':True,'case_id':request['case_id'],'expected':request['image_id'],'observed':failure['image_config_ids']}),flush=True)
                return
            receipt_path.write_text(json.dumps(receipt,indent=2)+'\n')
            bucket().put_object(PREFIX+cap['receipt_suffix'],json.dumps(receipt).encode())
            print(json.dumps({'official_task_oci_cli_verified':request['case_id'],'local_image_bytes_saved':0}),flush=True)

if __name__=='__main__':main()
