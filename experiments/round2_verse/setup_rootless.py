"""Genuine non-root Podman engine setup in the disposable Nebula worker.

No chroot executor, privileged containers, unconfined seccomp or host network for
actors. Only the trusted dependency/image preparation step uses host networking.
"""
from pathlib import Path
import hashlib
import json
import os
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request

ROOT=Path.cwd();OUT=ROOT/'output'


def main():
    assert sys.platform=='linux' and os.geteuid()==0
    env={k:v for k,v in os.environ.items() if k not in ('PYTHONHOME','PYTHONPATH')}
    records=[]
    def call(label,args,timeout=180,command_env=None):
        (OUT/'setup_progress.json').write_text(json.dumps({'phase':'starting','label':label})+'\n')
        cp=subprocess.run(args,env=command_env or env,capture_output=True,text=True,timeout=timeout)
        records.append({'label':label,'exit_code':cp.returncode,'stdout_tail':cp.stdout[-1500:],'stderr_tail':cp.stderr[-1500:]})
        (OUT/'setup_progress.json').write_text(json.dumps({'phase':'returned','label':label,'exit_code':cp.returncode})+'\n')
        if cp.returncode:raise RuntimeError(label+' failed')
        return cp
    summary={'engine_user':None,'parent_uid_map':Path('/proc/self/uid_map').read_text(),'records':records,'model_api_calls':0}
    try:
        call('install_rootless_tools',['dnf','install','-y','podman','buildah','crun','fuse-overlayfs','slirp4netns','shadow-utils'],240)
        username='verse_engine';uid=20001
        try:user=pwd.getpwnam(username)
        except KeyError:
            assert not any(p.pw_uid==uid for p in pwd.getpwall()),'Engine UID already belongs to another account'
            call('create_engine_user',['useradd','-u',str(uid),'-M','-d',str(ROOT/'engine-home'),'-s','/bin/bash',username])
            user=pwd.getpwnam(username)
        assert user.pw_uid==uid
        # Default useradd allocation is normally available; validate against the
        # worker's own UID/GID map rather than inventing unmappable subordinate IDs.
        for filename,mapname in [('/etc/subuid','uid_map'),('/etc/subgid','gid_map')]:
            text=Path(filename).read_text() if Path(filename).exists() else ''
            rows=[line.split(':') for line in text.splitlines() if line.startswith(username+':')]
            if not rows:
                start,count=200000,65536
                Path(filename).write_text(text+username+':'+str(start)+':'+str(count)+'\n');rows=[[username,str(start),str(count)]]
            ranges=[list(map(int,line.split())) for line in Path('/proc/self/'+mapname).read_text().splitlines()]
            for _,start,count in rows:
                lo,n=int(start),int(count)
                assert n>=65536 and any(lo>=inside and lo+n<=inside+length for inside,outside,length in ranges),'Insufficient subordinate ID space; do not weaken isolation'
        home=ROOT/'engine-home';runtime=ROOT/'engine-runtime'
        for folder in [home,runtime]:folder.mkdir(exist_ok=True);folder.chmod(0o700);os.chown(folder,uid,uid)
        child_env={**env,'HOME':str(home),'XDG_RUNTIME_DIR':str(runtime),'CONTAINERS_CONF':str(ROOT/'containers-stage1a.conf')}
        from engine_ns import start as start_private_engine_namespace
        namespace_prefix=start_private_engine_namespace(ROOT)
        summary['private_engine_namespace']=json.loads((ROOT/'engine-namespace.json').read_text())
        base=namespace_prefix+['runuser','-u',username,'--','podman','--storage-driver=vfs','--runtime=crun']
        def pod(label,args,timeout=240):return call(label,base+args,timeout,child_env)
        info=json.loads(pod('nonroot_engine_info',['info','--format=json']).stdout)
        assert info['host']['security']['rootless'] is True,'A rootful engine is never an acceptable fallback'
        summary['engine_user']={'name':username,'uid':uid,'rootless_security_flag':True,'uid_map':info['host'].get('idMappings')}
        summary['oci_runtime']=info['host'].get('ociRuntime')
        summary['kernel']=info['host'].get('kernel')
        summary['readonly_empty_sys_tmpfs']=True
        transfer=json.loads((ROOT/'private-transfer.json').read_text());opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        context=ROOT/'image-build-context';context.mkdir();context.chmod(0o755)
        for key,name,digest_key in [('base_get','cpu-base.oci.tar','base_sha256'),('dependencies_get','linux_site.tar.gz','dependencies_sha256')]:
            dst=ROOT/name
            with opener.open(transfer[key],timeout=180) as response,dst.open('wb') as f:
                while chunk:=response.read(1024**2):f.write(chunk)
            assert hashlib.sha256(dst.read_bytes()).hexdigest()==transfer[digest_key]
            dst.chmod(0o644)
        pod('load_cached_official_base',['load','-i',str(ROOT/'cpu-base.oci.tar')])
        with tarfile.open(ROOT/'linux_site.tar.gz') as tar:
            for m in tar:
                p=Path(m.name);assert not p.is_absolute() and '..' not in p.parts and p.parts[0]=='linux_site' and (m.isfile() or m.isdir())
            tar.extractall(context)
        git=context/'git-runtime';(git/'bin').mkdir(parents=True);(git/'lib').mkdir()
        binary=Path(shutil.which('git'));shutil.copy2(binary,git/'bin/git')
        libraries=subprocess.check_output(['ldd',str(binary)],text=True)
        for library in re.findall(r'=> (/[^\s]+)',libraries):
            if not Path(library).name.startswith(('libc.so','libm.so','libpthread.so','libdl.so','librt.so','ld-linux')):shutil.copy2(library,git/'lib'/Path(library).name)
        shutil.copyfile(ROOT/'Dockerfile.offline',context/'Dockerfile')
        pod('build_offline_python_image',['build','--isolation=chroot','--network=host','--pull=never','--build-arg','CPU_BASE_IMAGE='+transfer['config_digest'],'-t','trainingfree1-stage1a-cpu','-f',str(context/'Dockerfile'),str(context)],600)
        probe='import json,os;print(json.dumps({"uid":os.getuid(),"cap_eff":[x for x in open("/proc/self/status") if x.startswith("CapEff")],"uid_map":open("/proc/self/uid_map").read()}))'
        pod('nonroot_crun_network_none_probe',['run','--rm','--pull=never','--network=none','--http-proxy=false','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--cgroups=disabled','--pids-limit=-1','--tmpfs','/sys:ro,nosuid,nodev,noexec,size=64k','--tmpfs','/tmp:rw,nosuid,size=256m','trainingfree1-stage1a-cpu','python','-c',probe])
        maps=info['host']['idMappings']
        def actor_host_id(kind):
            row=next(x for x in maps[kind] if x['container_id']<=10001<x['container_id']+x['size'])
            return row['host_id']+10001-row['container_id']
        config={'container_host_uid':actor_host_id('uidmap'),'container_host_gid':actor_host_id('gidmap'),'engine_prefix':base,'engine_env':{'HOME':str(home),'XDG_RUNTIME_DIR':str(runtime),'CONTAINERS_CONF':str(ROOT/'containers-stage1a.conf')},'engine_uid':uid,'rootless_verified':True,'cpu_affinity':sorted(os.sched_getaffinity(0))[:12],'readonly_empty_sys_tmpfs':True}
        (ROOT/'engine-config.json').write_text(json.dumps(config,indent=2)+'\n');summary['passed']=True
    except Exception as error:
        summary.update(passed=False,error_type=type(error).__name__,error_message=str(error)[:400]);raise
    finally:
        (OUT/'rootless_setup_evidence.json').write_text(json.dumps(summary,indent=2)+'\n')

if __name__=='__main__':main()
