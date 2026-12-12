"""Trusted single-container adapters around pinned SWE/TB methods.

Constructed only by a per-case evaluator process, never loaded by optimizer g.
All images must already be cached and pinned. No Compose, pull, build or chroot
is available through the runtime shim. Official grader scripts remain unchanged.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import shlex


def full_task_manifest(folder):
    root=Path(folder).resolve();out={}
    for p in sorted(root.rglob('*')):
        rel=str(p.relative_to(root))
        if '.git' in p.relative_to(root).parts:continue
        if p.is_symlink():
            if not p.resolve().is_relative_to(root):raise ValueError('Task symlink escapes input')
            data=os.readlink(p).encode();kind='symlink'
        elif p.is_dir():continue
        else:data=p.read_bytes();kind='file'
        out[rel]={'sha256':hashlib.sha256(data).hexdigest(),'mode':p.lstat().st_mode&0o777,'type':kind}
    return {'files':out,'sha256':hashlib.sha256(json.dumps(out,sort_keys=True,separators=(',',':')).encode()).hexdigest()}



def strict_pytest_verdict(output, native_parser=None):
    """Use complete pytest terminal summaries, never numeric setup stderr.

    Preserve the pinned rule: some passed and no failed/error across ALL printed
    official sessions. No summary means infrastructure-unknown, never score zero.
    Raw stdout/stderr stay unchanged in the evidence archive.
    """
    clean=re.sub(r'\x1b\[[0-9;]*m','',output)
    summaries=[]
    for line in clean.splitlines():
        match=re.fullmatch(r'\s*(?:=+\s*)?(.+?)\s+in\s+[0-9.]+s(?:econds)?(?:\s+\([^)]*\))?\s*(?:=+)?\s*',line)
        if not match:continue
        counts=match.group(1).strip()
        if not re.fullmatch(r'\d+ (?:passed|failed|errors?|skipped|deselected|xfailed|xpassed|warnings?)(?:, \d+ (?:passed|failed|errors?|skipped|deselected|xfailed|xpassed|warnings?))*',counts):continue
        summaries.append(counts)
    if not summaries:return None
    totals={'passed':0,'failed':0,'error':0}
    for text in summaries:
        for count,name in re.findall(r'(\d+) (passed|failed|errors?)\b',text):totals['error' if name.startswith('error') else name]+=int(count)
    if not any(totals.values()):return None
    if native_parser is None:
        from verse.runtime.tb_env import _phi_from_pytest as native_parser
    return native_parser(str(totals['passed'])+' passed, '+str(totals['failed'])+' failed, '+str(totals['error'])+' error')

def make_tb_session(task_id, source, blueprint, expected_image):
    from verse.runtime.tb_env import TBContainerSession
    if not re.fullmatch(r'[A-Za-z0-9_.-]+',task_id) or blueprint['exclusion_reasons']:
        raise ValueError('Task not in the frozen single-container eligibility set')
    class OfflineTB(TBContainerSession):
        def __init__(self):
            super().__init__(task_id,src=source)
            self.use_compose=False;self.harbor_compose=False;self.exec_target=self.name
            self.img=expected_image
        def _pull_or_build(self,local_img,build_fn):
            # Never call build_fn: it is the upstream online pull/build fallback.
            if self._run('image inspect '+shlex.quote(local_img),timeout=60).returncode:
                raise RuntimeError('Pinned task image missing; no runtime fallback')
            return True
        def _run(self,args,timeout):
            cp=super()._run(args,timeout)
            # The upstream single-container path obtains WORKDIR via image inspect.
            # Preserve the official one-service Compose working_dir override.
            override=blueprint.get('working_dir')
            if override and cp.returncode==0 and args.startswith('image inspect ') and 'Config.WorkingDir' in args:
                import subprocess
                return subprocess.CompletedProcess(cp.args,cp.returncode,override+'\n',cp.stderr)
            return cp
        def score(self,run_id=None):
            # Run the exact native official runner/copy lifecycle. Then preserve
            # reward.json precedence and scope only its pytest fallback parser.
            native_verdict=super().score(run_id)
            reward_json=self._phi_from_reward_json()
            if reward_json is not None:verdict=reward_json;parser='native_reward_json'
            else:
                verdict=strict_pytest_verdict(self.last_test_output)
                parser='all_official_pytest_terminal_summaries'
                if verdict is None:verdict=self._phi_from_reward_txt();parser='native_reward_txt_or_infrastructure_unknown'
            self.phase2a_grade_evidence={'native_verdict':native_verdict,'adapted_verdict':verdict,'parser':parser,'official_runner_and_tests_modified':False,'raw_output_preserved':True}
            return verdict
        def _agent_network_none(self):return True
        def _separate_verifier(self):return False
    session=OfflineTB()
    env_args=['--init'] if blueprint.get('compose_init') else []
    for k,v in sorted(blueprint.get('environment',{}).items()):
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*',k):raise ValueError('Invalid compose environment name')
        env_args+=['-e',k+'='+str(v)]
    # Only standard log mounts survived eligibility filtering; actual host paths
    # are provided by the trusted case evaluator beneath its private staging root.
    logroot=Path(os.environ['VERSE_TRUSTED_EVAL_ROOT'])/'task-logs'/session.name;logroot.mkdir(parents=True,exist_ok=False)
    for volume in blueprint.get('log_mounts',[]):
        src,dst,*_=volume.split(':');folder=logroot/('agent' if src=='AGENT_LOGS' else 'task');folder.mkdir(exist_ok=True);folder.chmod(0o777)
        if src=='LOGS':
            nested=folder/'agent';nested.mkdir(exist_ok=True);nested.chmod(0o777)
        env_args+=['-v',str(folder)+':'+dst+':rw']
    os.environ['T2E_SWE_DOCKER_RUN_ARGS']=shlex.join(env_args)
    return session


def runtime_environment(root,engine_config,tb_roots):
    """Set only a child evaluator's environment, never global concurrent threads."""
    root=Path(root).resolve();(root/'tmp').mkdir(parents=True,exist_ok=True)
    os.environ.update(VERSE_ENGINE_CONFIG=str(Path(engine_config).resolve()),VERSE_TRUSTED_EVAL_ROOT=str(root),
        T2E_SWE_DOCKER=shlex.join([__import__('sys').executable,str(Path(__file__).with_name('engine.py').resolve())]),
        T2E_SWE_EXEC_BACKEND='docker',T2E_SWE_ALLOW_NET='0',T2E_SWE_JUDGE_ALLOW_NET='0',T2E_SWE_SCRUB_GIT='1',
        T2E_SWE_CONTAINER_CPUS='6',T2E_SWE_RUN_TIMEOUT='1800',T2E_TB_TEST_TIMEOUT='1800',
        T2E_SWE_INFRA_AS_ZERO='0',T2T_TB_TASKS=':'.join(k+'='+str(Path(v).resolve()) for k,v in tb_roots.items()),
        TMPDIR=str(root/'tmp'),UV_OFFLINE='1',PIP_NO_INDEX='1')
    import tempfile
    tempfile.tempdir=str(root/'tmp')
