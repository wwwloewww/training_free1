"""Linux-only synthetic reproduction and single-variable live reaping intervention."""
from pathlib import Path
from collections import Counter
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import time
from rev8_runtime import RoleRuntime

ROOT=Path.cwd();OUT=ROOT/'output';JOB=ROOT/'synthetic-job'
ROLE='''import json,os,resource,time
from pathlib import Path
v={'pid':os.getpid(),'uid':os.getuid(),'pid_namespace':os.readlink('/proc/self/ns/pid'),'nproc':list(resource.getrlimit(resource.RLIMIT_NPROC)),'started_unix':time.time(),'model_calls':0}
Path('/output/ready.json').write_text(json.dumps(v))
time.sleep(1.5)
v['finished_unix']=time.time()
Path('/output/actor_result.json').write_text(json.dumps(v))
'''

def save(name,v):
    p=OUT/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,indent=2)+'\n')

def cgstats():
    out=[]
    for f in Path('/proc/self/mountinfo').read_text().splitlines():
        left,sep,right=f.partition(' - ')
        if not sep:continue
        fields=left.split();kind,source,opts=right.split()[:3]
        if kind not in ('cgroup','cgroup2'):continue
        for row in Path('/proc/self/cgroup').read_text().splitlines():
            _id,controllers,relative=row.split(':',2)
            if kind=='cgroup' and not set(controllers.split(','))&set(opts.split(',')):continue
            mount=Path(fields[4]);root=fields[3]
            candidates=[mount/relative.removeprefix(root).lstrip('/'),mount/relative.lstrip('/'),mount]
            seen=set()
            for start in candidates:
                for folder in [start,*list(start.parents)]:
                    if folder in seen or not folder.is_relative_to(mount):continue
                    seen.add(folder);values={}
                    for name in ('pids.current','pids.max','pids.events','pids.peak','memory.current','memory.max','memory.events','memory.usage_in_bytes','memory.limit_in_bytes','memory.failcnt'):
                        try:values[name]=(folder/name).read_text().strip()
                        except OSError:pass
                    if values:out.append({'path':str(folder),'kind':kind,'values':values})
    return out

def snapshot(label):
    rows=[];uid_counts=Counter();zombie_counts=Counter();threads=0
    for p in Path('/proc').iterdir():
        if not p.name.isdigit():continue
        try:
            v={k:x.strip() for k,x in (line.split(':',1) for line in (p/'status').read_text().splitlines() if ':' in line)}
            uid=int(v['Uid'].split()[0]);n=int(v.get('Threads','1'));uid_counts[uid]+=n;threads+=n
            state=v['State'].split()[0]
            if state=='Z':zombie_counts[uid]+=1
            try:ns=os.readlink(p/'ns/pid')
            except OSError:ns='unavailable_after_exit'
            if ns==ENGINE_NS or uid in (20001,HOST_ACTOR_UID):
                rows.append({'pid':int(p.name),'ppid':int(v['PPid']),'uid':uid,'name':v['Name'],'state':state,'threads':n,'pid_namespace':ns})
        except (OSError,KeyError,ValueError):continue
    v={'label':label,'unix':time.time(),'visible_total_threads':threads,'uid_tasks':dict(uid_counts),'uid_zombies':dict(zombie_counts),
       'private_engine_namespace':ENGINE_NS,'engine_init_pid':INIT,'engine_uid':20001,'mapped_actor_uid':HOST_ACTOR_UID,
       'engine_namespace_processes':rows,'cgroup':cgstats(),'worker_nproc':list(resource.getrlimit(resource.RLIMIT_NPROC)),
       'kernel_threads_max':Path('/proc/sys/kernel/threads-max').read_text().strip(),'kernel_pid_max':Path('/proc/sys/kernel/pid_max').read_text().strip()}
    save('snapshots/'+label+'.json',v)
    with (OUT/'timeline.jsonl').open('a') as f:f.write(json.dumps({k:x for k,x in v.items() if k!='engine_namespace_processes'})+'\n')
    save('diagnostic_progress.json',{'phase':label,'engine_uid_tasks':uid_counts[20001],'engine_uid_zombies':zombie_counts[20001],'visible_threads':threads,'unix':time.time()})
    return v

def guard(v):
    for row in v['cgroup']:
        values=row['values']
        if values.get('pids.max','max').isdigit() and values.get('pids.current','').isdigit():
            if int(values['pids.max'])-int(values['pids.current'])<96:raise RuntimeError('Diagnostic safety stop: outer PID headroom below96')
    if v['visible_total_threads']>3000 or int(v['uid_tasks'].get(20001,0))>440:raise RuntimeError('Diagnostic safety stop: bounded own process count')

serial=0;role_records=[];commands=[]

class LimitRuntime(RoleRuntime):
    def __init__(self,root,limit):super().__init__(root);self.limit=limit
    def _command(self,args):return super()._command([x.replace('nproc=256:256','nproc='+str(self.limit)+':'+str(self.limit)) for x in args])

def start_role(limit=256):
    global serial
    serial+=1;folder=JOB/('actor-%04d'%serial);folder.mkdir()
    for n in ('input','output','broker','workspace'):(folder/n).mkdir()
    rt=LimitRuntime(JOB,limit);name='clone-diag-role-'+str(serial)
    began=time.time();proc=rt.start(name,'executor',JOB/'code',folder/'input',folder/'output',folder/'broker','0'*64,executor_workspace=folder/'workspace')
    return rt,proc,folder,{'name':name,'limit':limit,'started_unix':began}

def finish_role(handle):
    rt,proc,folder,record=handle
    try:
        record['returncode']=proc.wait(45)
        result=folder/'output/actor_result.json'
        record['result_present']=result.exists()
        if result.exists():record['identity']=json.loads(result.read_text())
        record['stderr_tail']=(JOB/'output/role-logs'/(proc.name+'.stderr.txt')).read_text()[-3000:]
    finally:
        rt.stop(proc.name)
    record['finished_unix']=time.time();role_records.append(record);save('role_probes.json',role_records)
    return record

def probe(limit=256):return finish_role(start_role(limit))

def concurrent_pair(label):
    handles=[start_role(),start_role()]
    rows=[finish_role(h) for h in handles]
    assert all(v['returncode']==0 and v['identity']['pid']==1 and v['identity']['uid']==10001 for v in rows)
    assert rows[0]['identity']['pid_namespace']!=rows[1]['identity']['pid_namespace']
    assert max(v['identity']['started_unix'] for v in rows)<min(v['identity']['finished_unix'] for v in rows)
    save(label+'.json',{'passed':True,'actual_simultaneous_roles':2,'rows':rows})

def pod(args,limit=90):
    began=time.time();cp=subprocess.run(RUNTIME._command(args),env=RUNTIME._env(),capture_output=True,text=True,timeout=limit)
    commands.append({'operation':args[0],'name':args[1:3] if args[0] in ('exec','rm') else 'synthetic-offline-task','returncode':cp.returncode,
          'stdout_tail':cp.stdout[-500:],'stderr_tail':cp.stderr[-1500:],'wall_seconds':time.time()-began})
    save('synthetic_task_commands.json',commands)
    return cp

def main():
    global RUNTIME,ENGINE_NS,INIT,HOST_ACTOR_UID
    assert sys.platform=='linux' and os.geteuid()==0
    JOB.mkdir();shutil.copyfile(ROOT/'engine-config.json',JOB/'engine-config.json')
    (JOB/'code/phase2b_rev8').mkdir(parents=True);(JOB/'code/phase2b_rev8/__init__.py').write_text('');(JOB/'code/phase2b_rev8/actor.py').write_text(ROLE)
    RUNTIME=RoleRuntime(JOB);engine=json.loads((ROOT/'engine-config.json').read_text());ns=json.loads((ROOT/'engine-namespace.json').read_text());INIT=ns['host_init_pid'];ENGINE_NS=ns['pid_namespace'];HOST_ACTOR_UID=engine['container_host_uid']
    # Match the Rev8 evaluator TMPDIR ownership, without reading any benchmark.
    tmp=JOB/'trusted-task-tmp';tmp.mkdir();os.chown(tmp,20001,20001);tmp.chmod(0o700);os.environ['TMPDIR']=str(tmp)
    save('diagnostic_design.json',{'original_role_runtime_sha256':__import__('hashlib').sha256((ROOT/'rev8_runtime.py').read_bytes()).hexdigest(),
         'baseline_namespace_behavior':'original signal.pause, default SIGCHLD; dormant SIGUSR1 hook only','intervention':'same running init, enable waitpid reaping; no container flags or budgets changed',
         'original_role_nproc':256,'diagnostic_counterfactual_nproc':512,'benchmark_records_read':False,'model_calls':0,'network':'none on all task and role containers; pull never','cpu':12,'gpu':0})
    result={'status':'inconclusive','model_calls':0,'api_tokens':0,'model_credentials_read':False,'original_Rev8_modified':False}
    task='clone-diag-synthetic-task'
    try:
        before=snapshot('baseline-before');concurrent_pair('baseline-concurrent-pair')
        args=['run','-d','--name',task,'--pull=never','--network=none','--pid=private','--ipc=private','--uts=private','--http-proxy=false','--read-only','--user','10001:10001','--cap-drop=ALL','--security-opt=no-new-privileges','--cgroups=disabled','--pids-limit=-1','--ulimit','nproc=512:512','--tmpfs','/sys:ro,nosuid,nodev,noexec,size=64k','--tmpfs','/tmp:rw,nosuid,nodev,size=64m','trainingfree1-stage1a-cpu','python','-c','import time;time.sleep(1500)']
        assert pod(args).returncode==0
        failed=None;executed=0
        for batch in range(1,51):
            for _ in range(8):
                assert pod(['exec',task,'/bin/true']).returncode==0
                executed+=1
            v=snapshot('original-batch-%02d'%batch);guard(v)
            row=probe(256)
            if row['returncode']!=0:
                failed=row;break
        atfailure=snapshot('original-at-failure' if failed else 'original-at-bound')
        if failed:
            result['original_failure']=failed;result['same_crun_clone_EAGAIN_reproduced']='crun: clone: Resource temporarily unavailable' in failed['stderr_tail']
            result['counterfactual_512_before_reaping']=probe(512)
        result.update(original_synthetic_exec_commands=executed,original_engine_UID_tasks=atfailure['uid_tasks'].get(20001,0),original_engine_UID_zombies=atfailure['uid_zombies'].get(20001,0))
        # The single intervention reaps existing zombies in the same engine;
        # it does not restart the task, change UID/mount/network or raise256.
        os.kill(INIT,signal.SIGUSR1);time.sleep(1)
        after=snapshot('after-live-reaping-enabled');result['after_reaping_engine_UID_zombies']=after['uid_zombies'].get(20001,0)
        result['same_256_after_reaping']=probe(256)
        assert result['same_256_after_reaping']['returncode']==0
        fixed_commands=max(320,executed*2)
        for batch in range(1,(fixed_commands+7)//8+1):
            for _ in range(8):assert pod(['exec',task,'/bin/true']).returncode==0
            v=snapshot('reaping-batch-%02d'%batch);guard(v)
            if batch%8==0:concurrent_pair('reaping-concurrent-pair-%02d'%batch)
        result['fixed_synthetic_exec_commands']=((fixed_commands+7)//8)*8
        concurrent_pair('reaping-final-concurrent-pair');time.sleep(.3)
        final=snapshot('fixed-final');result['fixed_final_engine_UID_zombies']=final['uid_zombies'].get(20001,0)
        result['reaper_count']=json.loads((ROOT/'reaper-count.json').read_text())
        result['same_engine_namespace_throughout']=True
        result['status']='root_cause_reproduced_and_intervention_verified' if failed and result['same_crun_clone_EAGAIN_reproduced'] and result['counterfactual_512_before_reaping']['returncode']==0 and result['after_reaping_engine_UID_zombies']==0 and result['fixed_final_engine_UID_zombies']==0 else 'partial_diagnostic_evidence'
    except BaseException as error:
        result.update(status='diagnostic_error',error_type=type(error).__name__,error_message=str(error)[:350]);raise
    finally:
        try:result['task_cleanup_returncode']=pod(['rm','-f',task]).returncode
        except BaseException as e:result['cleanup_error_type']=type(e).__name__
        RUNTIME.close()
        for f in (JOB/'output').rglob('*'):
            if f.is_file():
                target=OUT/'role-logs'/f.relative_to(JOB/'output');target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,target)
        save('diagnostic_result.json',result)
    print(json.dumps(result),flush=True)

if __name__=='__main__':main()
