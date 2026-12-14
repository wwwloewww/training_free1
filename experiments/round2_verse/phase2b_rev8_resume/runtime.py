"""Trusted Nebula launcher for minimal, disjoint g/h role filesystems."""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROLES = {'optimizer', 'executor', 'outer_meta'}
PROTECTED = ('/tests', '/domains', '/vault', '/grader', '/proxy', '/workspace/s0',
             '/excluded_tasks.json', '/code/verse/runtime/swe_judge.py',
             '/code/api_runtime.py', '/code/broker.py')
FORBIDDEN_CODE_NAMES = {'broker.py', 'api_runtime.py', 'imo_domain.py', 'swe_judge.py',
                        'budget.py', 'gate_policy.py', 'private-offline.json', 'private-transfer.json'}
COMMON_ROLE_FILES = {'frontend_bridge.py', 'isolation.py', 'abc.schema.json',
                     'phase2b_rev8_resume/__init__.py', 'phase2b_rev8_resume/actor.py', 'phase2b_rev8_resume/codec.py', 'phase2b_rev8_resume/codec_core.py', 'phase2b_rev8_resume/pid_isolation.py',
                     'verse/__init__.py', 'verse/evolution/hooks_runtime.py'}
EXTRA_ROLE_FILES = {'executor': {'phase2b_rev8_resume/native_executor.py', 'verse/workspace.py'},
                    'optimizer': {'phase2b_rev8_resume/g_loader.py'}, 'outer_meta': {'phase2b_rev8_resume/g_loader.py'}}


class RoleProcess:
    def __init__(self, process, stdout, stderr, name, runtime):
        self.process=process;self.stdout=stdout;self.stderr=stderr;self.name=name;self.runtime=runtime

    def wait(self, timeout):
        try:return self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.runtime.stop(self.name)
            if self.process.poll() is None:self.process.terminate()
            self.process.wait(timeout=30)
            raise
        finally:self.stdout.close();self.stderr.close()


class RoleRuntime:
    def __init__(self, job_root):
        if sys.platform!='linux':raise RuntimeError('All role execution is Nebula Linux only')
        self.root=Path(job_root).resolve()
        self.engine=json.loads((self.root/'engine-config.json').read_text())
        if self.engine.get('rootless_verified') is not True or self.engine.get('engine_uid')!=20001:
            raise PermissionError('Verified UID20001 rootless engine required')
        self.active=set()

    def _local(self, path):
        path=Path(path)
        if not path.is_dir() or path.is_symlink() or not path.resolve().is_relative_to(self.root):
            raise PermissionError('Role mount must be inside the new private run root')
        return path.resolve()

    def _env(self):
        return {key:value for key,value in {**os.environ,**self.engine['engine_env']}.items()
                if not re.search(r'(?i)api.*key|secret|token|authorization|credential|accesskey|(?:https?|all)_proxy',key)}

    def _command(self, args):
        command=list(self.engine['engine_prefix'])
        cpus=self.engine.get('cpu_affinity')
        if cpus:command=['taskset','-c',','.join(map(str,cpus))]+command
        return command+args

    def own_writable(self, folder):
        folder=self._local(folder)
        for item in (folder,*folder.rglob('*')):
            if item.is_symlink():raise PermissionError('Role writable tree may not contain a symlink')
            os.chown(item,self.engine['container_host_uid'],self.engine['container_host_gid'])

    def start(self, name, role, code, inputs, output, broker_directory, capability, *,
              executor_workspace=None, proposal_workspace=None, optimizer_assets=None):
        if role not in ROLES or not re.fullmatch(r'[a-z0-9][a-z0-9-]{1,80}',name) or name in self.active:
            raise ValueError('Unique bound role/container name required')
        if not isinstance(capability,str) or not re.fullmatch('[0-9a-f]{64}',capability):
            raise PermissionError('Explicit role capability required')
        code=self._local(code);inputs=self._local(inputs);output=self._local(output);broker_directory=self._local(broker_directory)
        for path in code.rglob('*'):
            if path.is_symlink() or path.name in FORBIDDEN_CODE_NAMES or path.name.startswith('private-'):
                raise PermissionError('Trusted/evaluator source or symlink in role code')
            if path.is_file() and str(path.relative_to(code)) not in COMMON_ROLE_FILES | EXTRA_ROLE_FILES[role]:
                raise PermissionError('Undeclared file in minimal role code mount')
        mounts=[(code,'/code','ro'),(inputs,'/input','ro'),(output,'/output','rw'),(broker_directory,'/broker','ro')]
        self.own_writable(output)
        if role=='executor':
            if executor_workspace is None or optimizer_assets is not None or proposal_workspace is not None:
                raise PermissionError('Executor must receive its own fresh S0 and no g/proposal mount')
            executor_workspace=self._local(executor_workspace);self.own_writable(executor_workspace)
            mounts.append((executor_workspace,'/workspace/s0','rw'))
        else:
            if executor_workspace is not None or optimizer_assets is None or proposal_workspace is None:
                raise PermissionError('g cannot receive target S0; explicit g/proposal trees required')
            optimizer_assets=self._local(optimizer_assets);proposal_workspace=self._local(proposal_workspace)
            self.own_writable(optimizer_assets);self.own_writable(proposal_workspace)
            mounts.extend([(optimizer_assets,'/workspace/g','rw' if role=='outer_meta' else 'ro'),
                           (proposal_workspace,'/workspace/proposal','ro' if role=='outer_meta' else 'rw')])
        sources=[source for source,_,_ in mounts]
        for i,left in enumerate(sources):
            if left==self.root:raise PermissionError('The private job root is never a role mount')
            for right in sources[i+1:]:
                if left.is_relative_to(right) or right.is_relative_to(left):
                    raise PermissionError('Role mount sources must be disjoint trees')
        args=['run','--rm','--name',name,'--pull=never','--network=none','--pid=private','--ipc=private','--uts=private',
              '--http-proxy=false','--read-only','--user','10001:10001','--cap-drop=ALL','--security-opt=no-new-privileges',
              '--cgroups=disabled','--pids-limit=-1','--ulimit','nproc=256:256',
              '--tmpfs','/sys:ro,nosuid,nodev,noexec,size=64k','--tmpfs','/tmp:rw,nosuid,nodev,size=256m',
              '--workdir','/workspace/s0' if role=='executor' else '/workspace/proposal']
        for source,target,mode in mounts:args+=['-v',str(source)+':'+target+':'+mode]
        args+=['-e','VERSE_ROLE='+role,'-e','VERSE_BROKER_CAPABILITY='+capability,
               '-e','PYTHONDONTWRITEBYTECODE=1','-e','PYTHONPATH=/code',
               '-e','HF_HUB_OFFLINE=1','-e','TRANSFORMERS_OFFLINE=1',
               'trainingfree1-stage1a-cpu','python','-B','-m','phase2b_rev8_resume.actor']
        logdir=self.root/'output/role-logs';logdir.mkdir(parents=True,exist_ok=True)
        stdout=(logdir/(name+'.stdout.txt')).open('w');stderr=(logdir/(name+'.stderr.txt')).open('w')
        process=subprocess.Popen(self._command(args),env=self._env(),stdout=stdout,stderr=stderr)
        self.active.add(name)
        return RoleProcess(process,stdout,stderr,name,self)

    def stop(self, name):
        if name not in self.active:return
        result=subprocess.run(self._command(['rm','-f',name]),env=self._env(),capture_output=True,timeout=60)
        if result.returncode not in (0,1):raise RuntimeError('Role cleanup failed')
        self.active.discard(name)

    def close(self):
        for name in tuple(self.active):self.stop(name)
