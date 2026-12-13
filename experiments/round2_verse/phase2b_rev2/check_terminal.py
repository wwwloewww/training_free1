"""Read-only final task-state and scoped multipart check; never stop other jobs."""
from pathlib import Path
import concurrent.futures
import json
import os
import re
import subprocess
import time
from infra.oss import bucket,PREFIX

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev2'
TERMINAL={'KILLED','FAILED','SUCCESS','SUCCEEDED','STOPPED','CANCELLED','CANCELED'}


def main():
    assert (WORK/'STOP_LOSS.json').exists()
    runs=[p.parent for p in WORK.glob('verse-phase2b-rev2-*/task.json')]
    assert len(runs)==4
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    def inspect(run):
        task=json.loads((run/'task.json').read_text())['task_id']
        cp=subprocess.run(['nebula-cli','task','get',task],env=env,capture_output=True,text=True,timeout=90)
        clean=re.sub(r'\x1b\[[0-9;]*m','',cp.stdout)
        match=re.search(r'^\s*Status\s+(\S+)',clean,re.MULTILINE)
        if cp.returncode or not match:raise RuntimeError('Official task state unavailable; no terminal claim')
        record={'task_id':task,'checked_unix':time.time(),'cli_exit_code':cp.returncode,'platform_status':match.group(1)}
        (run/'platform-check.json').write_text(json.dumps(record,indent=2)+'\n')
        if record['platform_status'] not in TERMINAL:raise RuntimeError('Own submitted task still active')
        return {'run':run.name,**record}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:states=list(pool.map(inspect,runs))
    store=bucket();store.session.session.trust_env=False
    response=store.list_multipart_uploads(prefix=PREFIX+'round2_verse/phase2b_rev2/')
    assert not response.is_truncated and not response.upload_list,'Scoped incomplete uploads require inspection, never modify historical uploads'
    record={'schema':'verse-phase2b-rev2-shutdown/v1','known_submitted_remote_tasks':states,
        'all_own_remote_runs_terminal':True,'other_project_jobs_stopped':False,
        'STOP_LOSS_blocks_new_research_submissions':True,'model_API_key_read':False,'model_api_calls':0,'api_tokens':0,
        'remaining_authorized_work':'source/receipt-only delivery, cleanup, LOG append and main push',
        'new_prefix_incomplete_multipart_uploads':0,'historical_multipart_or_objects_modified':False,'checked_unix':time.time()}
    (WORK/'stop_loss_process_shutdown.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({'own_remote_tasks':len(states),'all_terminal':True,'scoped_incomplete_multipart_uploads':0}))


if __name__=='__main__':main()
