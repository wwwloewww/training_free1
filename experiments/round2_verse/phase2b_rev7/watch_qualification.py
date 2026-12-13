"""Foreground storage/status pump for the authorized offline shards.

No scheduling service, benchmark execution or model provider runs on this host.
Only polls existing task IDs and verifies their run-scoped OSS objects with CLI.
"""
from pathlib import Path
import argparse
import concurrent.futures
import json
import subprocess
import sys
import time


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dirs',nargs='+',type=Path,required=True);a=ap.parse_args()
    assert len(a.run_dirs)==len(set(a.run_dirs)) and all((r/'task.json').exists() for r in a.run_dirs)
    previous={}
    def one(r):
        cp=subprocess.run([sys.executable,str(Path(__file__).with_name('poll.py')),'--run-dir',str(r)],capture_output=True,text=True,timeout=4*3600)
        with (r/'status-pump.log').open('a') as handle:handle.write(cp.stdout+cp.stderr)
        if not (r/'latest-status.json').exists():return r,{'status':'initializing_no_business_status','poll_exit_code':cp.returncode}
        status=json.loads((r/'latest-status.json').read_text());progress=status.get('compat_progress',{})
        result={k:status[k] for k in ('status','terminal','exit_code','model_api_calls','api_tokens','mode','operation','model','phase','completed_questions','total_questions','rev7_model_api_calls','rev7_api_tokens','unknown_requests','revision_unknown_requests','historical_unknown_requests','maximum_active_requests','charged_tokens','objects_verified','bytes_verified','errors') if k in status}
        result.update({k:progress[k] for k in ('phase','case_number','case_count','case_id','domain','qualified_count','excluded_count','unexecuted_count') if k in progress})
        platform_path=r/'platform-check.json'
        platform=json.loads(platform_path.read_text()) if platform_path.exists() else {}
        if platform.get('platform_status') in ('KILLED','FAILED','SUCCESS','STOPPED','CANCELED','CANCELLED') and not result.get('terminal'):
            result.update(terminal=True,platform_terminal_no_business_archive=True,platform_status=platform['platform_status'])
        result['poll_exit_code']=cp.returncode
        return r,result
    while True:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            states=list(pool.map(one,a.run_dirs))
        for r,state in states:
            if previous.get(str(r))!=state:print(json.dumps({'run':r.name,**state}),flush=True)
            previous[str(r)]=state
        if all(x[1].get('terminal') for x in states):break
        time.sleep(45)


if __name__=='__main__':main()
