"""Linux trusted-host metadata census and a zero-model post-stress role launch."""
from pathlib import Path
import json
import os
import resource
import shutil
import sys
import time
from .runtime import RoleRuntime

def census(root):
    root=Path(root);engine=json.loads((root/'engine-config.json').read_text());ns=json.loads((root/'engine-namespace.json').read_text())
    assert os.readlink('/proc/'+str(ns['host_init_pid'])+'/ns/pid')==ns['pid_namespace']
    zombies=[];tasks=0
    for f in Path('/proc').iterdir():
        if not f.name.isdigit():continue
        try:
            v=dict(line.split(':',1) for line in (f/'status').read_text().splitlines() if ':' in line)
            if int(v['Uid'].split()[0])!=engine['engine_uid']:continue
            tasks+=int(v.get('Threads','1'))
            if v['State'].strip().startswith('Z'):zombies.append({'pid':int(f.name),'ppid':int(v['PPid']),'name':v['Name'].strip()})
        except (OSError,KeyError,ValueError):continue
    return {'engine_uid':engine['engine_uid'],'tasks':tasks,'zombies':zombies,'namespace_init_pid':ns['host_init_pid']}

def assert_healthy(root):
    deadline=time.monotonic()+3
    while True:
        value=census(root)
        if not value['zombies']:break
        if time.monotonic()>deadline:raise RuntimeError('Private engine PID1 did not reap exited monitors')
        time.sleep(.05)
    reaper=json.loads((Path(root)/'reaper-count.json').read_text())
    assert reaper['mode']=='blocked_SIGCHLD_sigwait_waitpid' and reaper['reaped']>0
    return {**value,'reaper':reaper,'passed':True,'model_api_calls':0}

def role_probe(root):
    assert sys.platform=='linux' and os.geteuid()==0
    root=Path(root);job=root/'output/reaper-role-probe';job.mkdir();shutil.copyfile(root/'engine-config.json',job/'engine-config.json')
    code=job/'code/phase2b_rev8_resume';code.mkdir(parents=True);(code/'__init__.py').write_text('')
    (code/'actor.py').write_text("import os,json,resource\nfrom pathlib import Path\nv={'pid':os.getpid(),'uid':os.getuid(),'namespace':os.readlink('/proc/self/ns/pid'),'nproc':list(resource.getrlimit(resource.RLIMIT_NPROC))}\nPath('/output/actor_result.json').write_text(json.dumps(v))\n")
    for n in ('inputs','output','broker','workspace'):(job/n).mkdir()
    runtime=RoleRuntime(job);proc=runtime.start('phase2b-rev8-resume-reaper-probe','executor',job/'code',job/'inputs',job/'output',job/'broker','0'*64,executor_workspace=job/'workspace')
    try:
        rc=proc.wait(60);value=json.loads((job/'output/actor_result.json').read_text());assert rc==0 and value['pid']==1 and value['uid']==10001 and value['nproc']==[256,256]
        assert value['namespace']!=os.readlink('/proc/self/ns/pid')
    finally:runtime.stop(proc.name)
    return {'passed':True,'returncode':rc,'identity':value,'original_nproc256_preserved':True,'model_api_calls':0}
