"""Trusted private parent PID/mount namespace for a nested rootless engine.

The Nebula outer /proc has locked masked mounts. A rootless child cannot mount a
new procfs over that view. The already-privileged *trusted worker bootstrap*
creates a new private PID/mount namespace and mounts proc for that namespace
before dropping to the non-root engine user. No container gains privileges,
no host proc is bound into an actor, and no platform security setting changes.
"""
import ctypes
import json
import os
from pathlib import Path
import signal
import sys
import time


def call_unshare(flags):
    libc=ctypes.CDLL(None,use_errno=True)
    if libc.unshare(flags):raise OSError(ctypes.get_errno(),os.strerror(ctypes.get_errno()))


def mount(source,target,kind,flags):
    libc=ctypes.CDLL(None,use_errno=True)
    libc.mount.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_char_p,ctypes.c_ulong,ctypes.c_void_p]
    if libc.mount(source,target,kind,flags,None):raise OSError(ctypes.get_errno(),os.strerror(ctypes.get_errno()))


def start(root):
    root=Path(root);r,w=os.pipe();child=os.fork()
    if child==0:
        os.close(r)
        try:
            call_unshare(0x00020000)  # CLONE_NEWNS, private mount changes only
            mount(None,b'/',None,16384|262144)  # MS_REC | MS_PRIVATE
            call_unshare(0x20000000)  # CLONE_NEWPID; next child is init
            ready_r,ready_w=os.pipe();pid=os.fork()
            if pid==0:
                os.close(ready_r)
                mount(b'proc',b'/proc',b'proc',2|4|8)  # nosuid,nodev,noexec
                os.write(ready_w,b'1');os.close(ready_w);os.close(w)
                # Do not retain task/platform environment or open log descriptors.
                os.environ.clear();os.environ['PATH']='/usr/sbin:/usr/bin:/sbin:/bin'
                signal.signal(signal.SIGTERM,lambda *_:os._exit(0))
                # Block CHLD before the drain/wait loop to avoid a lost wakeup.
                # Only this trusted private PID1 changes its own signal mask;
                # nsenter/runuser actors do not inherit it from this process.
                signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGCHLD})
                reaped = 0
                with open('/dev/null','rb') as f:os.dup2(f.fileno(),0)
                with open('/dev/null','ab') as f:os.dup2(f.fileno(),1);os.dup2(f.fileno(),2)
                while True:
                    changed = False
                    while True:
                        try:
                            dead, _status = os.waitpid(-1, os.WNOHANG)
                        except ChildProcessError:
                            break
                        if dead == 0:
                            break
                        reaped += 1
                        changed = True
                    if changed:
                        pending = root/'reaper-count.pending'
                        pending.write_text(json.dumps({'reaped':reaped,'mode':'blocked_SIGCHLD_sigwait_waitpid'}))
                        pending.chmod(0o600)
                        os.replace(pending, root/'reaper-count.json')
                    signal.sigwait({signal.SIGCHLD})
            os.close(ready_w)
            assert os.read(ready_r,1)==b'1';os.close(ready_r)
            os.write(w,json.dumps({'host_init_pid':pid}).encode());os.close(w)
            os.waitpid(pid,0);os._exit(0)
        except BaseException as error:
            try:
                os.write(w,json.dumps({'error_type':type(error).__name__,'error':str(error)[:200]}).encode());os.close(w)
            except OSError:pass
            os._exit(1)
    os.close(w);data=b''
    while True:
        chunk=os.read(r,4096)
        if not chunk:break
        data+=chunk
    os.close(r);record=json.loads(data)
    if 'host_init_pid' not in record:raise RuntimeError('Private engine namespace refused: '+record.get('error','unknown'))
    pid=record['host_init_pid'];record.update(wrapper_pid=child,pid_namespace=os.readlink('/proc/'+str(pid)+'/ns/pid'),mount_namespace=os.readlink('/proc/'+str(pid)+'/ns/mnt'),trusted_bootstrap_only=True,actor_host_proc_bind=False)
    (root/'engine-namespace.json').write_text(json.dumps(record,indent=2)+'\n')
    return ['nsenter','-t',str(pid),'-m','-p','--']


def stop(root):
    path=Path(root)/'engine-namespace.json'
    if not path.exists():return
    data=json.loads(path.read_text());pid=data['host_init_pid']
    try:
        if os.readlink('/proc/'+str(pid)+'/ns/pid')!=data['pid_namespace']:raise RuntimeError('Namespace process identity changed; refusing cleanup')
        os.kill(pid,signal.SIGTERM)
    except (ProcessLookupError,FileNotFoundError):pass
    data['stop_requested']=True;path.write_text(json.dumps(data,indent=2)+'\n')
