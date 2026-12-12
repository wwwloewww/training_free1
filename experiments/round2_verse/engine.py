"""Trusted rootless Podman shim for pinned SWE/TB helpers; never mounted to g.

Runtime commands cannot pull, build, use Compose, enable network, mount arbitrary
paths or acquire privilege. CPU affinity is enforced on engine/exec descendants;
cgroups are unavailable in the delegated namespace and are never claimed active.
Preparation is a separate trusted path before this shim is used.
"""
from pathlib import Path
import json
import os
import subprocess
import sys


def normalize(argv):
    if not argv or argv[0] not in {'run','exec','inspect','image','rm','cp'}:
        raise ValueError('Only cached single-container runtime commands are allowed')
    if argv[0]=='image' and (len(argv)<2 or argv[1]!='inspect'):
        raise ValueError('No runtime image mutation')
    banned=('--privileged','--device','--pid','--ipc','--uts','--userns','--cap-add','--security-opt','--network','--net','--sysctl','--cgroup-parent','--volumes-from','--entrypoint')
    if argv[0]=='run':
        clean=[];i=1
        while i<len(argv):
            a=argv[i]
            if a in ('--network','--net'):
                if i+1>=len(argv) or argv[i+1]!='none':raise ValueError('Network must be none')
                i+=2;continue
            if a in ('--network=none','--net=none'):i+=1;continue
            if a.startswith('--cpus='):
                if float(a.split('=',1)[1])>12:raise ValueError('CPU request exceeds allocation')
                i+=1;continue
            if any(a==b or a.startswith(b+'=') for b in banned):raise ValueError('Unsafe runtime flag '+a)
            if a in ('-v','--volume') or a.startswith('--volume='):
                v=(argv[i+1] if a in ('-v','--volume') else a.split('=',1)[1])
                src=v.split(':')[0];allowed=Path(os.environ['VERSE_TRUSTED_EVAL_ROOT']).resolve()
                if not Path(src).resolve().is_relative_to(allowed):raise ValueError('Mount outside trusted evaluator staging')
            clean.append(a);i+=1
        return ['run','--pid=private','--ipc=private','--uts=private','-e','UV_OFFLINE=1','-e','PIP_NO_INDEX=1','--tmpfs','/sys:ro,nosuid,nodev,noexec,size=64k','--pull=never','--network=none','--http-proxy=false','--cap-drop=ALL','--security-opt=no-new-privileges','--cgroups=disabled','--pids-limit=-1','--ulimit','nproc=512:512']+clean
    return argv


def main():
    if sys.platform!='linux':raise SystemExit('Nebula Linux only')
    config=json.loads(Path(os.environ['VERSE_ENGINE_CONFIG']).read_text())
    assert config['rootless_verified'] and config['engine_uid'] != 0
    raw=sys.argv[1:];argv=normalize(raw)
    if raw and raw[0]=='run':
        # Native SWE temporary directories are mode 0700 owned by the trusted
        # evaluator. Hand only allowlisted staging mounts to the mapped engine
        # UID; g/h assets and immutable source trees are never candidates here.
        volumes=[]
        for i,arg in enumerate(raw):
            if arg in ('-v','--volume'):volumes.append(raw[i+1])
            elif arg.startswith('--volume='):volumes.append(arg.split('=',1)[1])
        for volume in volumes:
            source=Path(volume.split(':')[0]).resolve()
            for item in [source,*source.rglob('*')] if source.is_dir() else [source]:
                if item.is_symlink():
                    if not item.resolve().is_relative_to(Path(os.environ['VERSE_TRUSTED_EVAL_ROOT']).resolve()):raise ValueError('Staging symlink escape')
                    continue
                os.chown(item,config['engine_uid'],config['engine_uid'])
    base=config['engine_prefix']
    cpus=config.get('cpu_affinity')
    if cpus:base=['taskset','-c',','.join(map(str,cpus))]+base
    result=subprocess.run(base+argv,env={**os.environ,**config['engine_env']})
    raise SystemExit(result.returncode)

if __name__=='__main__':main()
