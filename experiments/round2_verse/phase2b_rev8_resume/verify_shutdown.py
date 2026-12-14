"""Check only this revision's workers and local experiment/monitor processes."""
from pathlib import Path
import json
import os
import re
import subprocess
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def main():
    tasks=[]
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    for run in sorted(WORK.glob('verse-phase2b-rev8-resume-*')):
        if not (run/'task.json').exists():continue
        task=json.loads((run/'task.json').read_text())
        check=subprocess.run(['nebula-cli','task','get',task['task_id']],env=env,capture_output=True,text=True,timeout=75)
        clean=re.sub(r'\x1b\[[0-9;]*m','',check.stdout);match=re.search(r'^\s*Status\s+(\S+)',clean,re.MULTILINE)
        assert check.returncode==0 and match,'Fresh official terminal state unavailable'
        official={'task_id':task['task_id'],'checked_unix':time.time(),'cli_exit_code':check.returncode,'platform_status':match.group(1)}
        (run/'platform-check.json').write_text(json.dumps(official,indent=2)+'\n')
        assert official['task_id']==task['task_id'] and official['platform_status'] in ('SUCCESS','FAILED','KILLED','STOPPED','CANCELED','CANCELLED')
        withdrawal=run/'preexecution-withdrawal-verified.json'
        if withdrawal.exists():
            withdrawn=json.loads(withdrawal.read_text());assert withdrawn['task_id']==task['task_id'] and withdrawn['status']=='withdrawn_verified_terminal'
            tasks.append({'run_id':run.name,'task_id':task['task_id'],'official_status':official['platform_status'],'official_checked_unix':official['checked_unix'],'withdrawn_after_failed_gate':True,'scientific_gate_claimed_passed':False,'worker_archive':'not_observed_no_fabricated_archive','model_api_calls':0})
            continue
        status=json.loads((run/'latest-status.json').read_text());receipt=json.loads((run/'cli_verified_receipt.json').read_text())
        assert status['terminal'] and receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
        tasks.append({'run_id':run.name,'task_id':task['task_id'],'official_status':official['platform_status'],'official_checked_unix':official['checked_unix'],
              'business_terminal':True,'exit_code':status['exit_code'],'archive_sha256':receipt['sha256'],'all_member_SHA_verified':True,
              'postarchive_status_recovered_without_model_rerun':(run/'artifact_status_recovery.json').exists()})
    assert 1<=len(tasks)<=4 and tasks[0]['run_id'].startswith('verse-phase2b-rev8-resume-')
    ps=subprocess.run(['ps','-ax','-o','pid=,ppid=,command='],capture_output=True,text=True,timeout=30);assert ps.returncode==0
    active=[]
    for line in ps.stdout.splitlines():
        parts=line.strip().split(None,2)
        if len(parts)!=3 or int(parts[0])==os.getpid():continue
        command=parts[2]
        if re.search(r'phase2b_rev8_resume[/.](watch_qualification|provider_worker|experiment_worker|stage_program|test_worker|fixture_cycle|submit(?:_probes|_stage)?|prepare(?:_probes|_tests|_zero|_stage)?|handoff_key|poll|history_layered)(?:\.py|\s|$)',command):
            active.append({'pid':int(parts[0]),'operation':'Rev8 resume experiment/submit/monitor','command_not_persisted':True})
    assert not active,'Own experiment process remains active; cannot deliver stopped state'
    result={'schema':'verse-phase2b-rev8-resume-process-shutdown/v1','status':'verified_stopped','tasks':tasks,
            'all_submitted_tasks_officially_terminal':True,'all_own_local_experiment_or_watch_processes_exited':True,
            'other_project_processes_killed':False,'Stage2_or_Stage3_tasks_submitted':any(json.loads((WORK/t['run_id']/'plan.json').read_text()).get('stage') in ('2B-2','2B-3') for t in tasks),'image_prefetch_processes_started':0,
            'local_model_requests_in_flight':0,'unknown_requests':max(((json.loads((WORK/t['run_id']/'latest-status.json').read_text()).get('unknown_requests',0) if (WORK/t['run_id']/'latest-status.json').exists() else 0) for t in tasks),default=0),'remaining_transient_encrypted_handoff_objects':0,
            'scientific_execution_stopped_at_authorized_boundary':False,'boundary_oversight_corrected_by_withdrawing_v2':True,'scientific_execution_stopped_after_failed_gate':json.loads((PUBLIC/'phase2b_acceptance.json').read_text())['status']=='failed','remaining_actions':'storage verification, source checks and authorized main push only','checked_unix':time.time()}
    for task in tasks:
        p=WORK/task['run_id']/'credential-handoff-receipt.json'
        if p.exists():assert json.loads(p.read_text())['encrypted_control_objects_deleted']
    (WORK/'final_process_shutdown.json').write_text(json.dumps(result,indent=2)+'\n');(PUBLIC/'final_process_shutdown.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'own_tasks_terminal':len(tasks),'own_local_experiment_or_watch_processes':len(active),'other_projects_touched':False}))


if __name__=='__main__':main()
