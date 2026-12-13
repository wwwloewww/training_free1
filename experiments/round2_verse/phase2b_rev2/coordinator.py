"""Trusted one-round coordinator. This module never enters any role mount.

The backend owns task records and private grading. Its execute method must use
the supplied executor callback; the only model route is that actor's role UDS.
Probe results are filtered here before crossing into the optimizer container.
"""
from __future__ import annotations
import ast
import difflib
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
from isolation import audit_asset, fresh_s0, tree_manifest, validate_blocks
from .codec import ALIASES
from .rpc import start_role_server
from .runtime import COMMON_ROLE_FILES, EXTRA_ROLE_FILES, RoleRuntime
from .visibility import PROBES, ProbeFirewall, scalar_feedback

ASSET_FILES=('prompt.md','search.md','notes.md','teacher_code/hooks.py')
H_FILES={'system_prompt.md','workflow.md','memory.md','tool_notes.md','harness_code/hooks.py'}


def assert_identity(seed, expected_s0, assets, expected_g):
    if tree_manifest(seed)!=expected_s0 or tree_manifest(assets)!=expected_g:
        raise PermissionError('S0/g bytes or modes changed before any model call')


def audit_harness(root):
    issues=[];root=Path(root)
    for p in root.rglob('*'):
        rel=p.relative_to(root).as_posix()
        if p.is_symlink():issues.append({'path':rel,'category':'symlink'});continue
        if p.is_dir():continue
        if rel not in H_FILES and not (rel.startswith(('skills/','tool_notes/','middleware/','subagents/')) and rel.endswith('.md')):
            issues.append({'path':rel,'category':'unreviewed_harness_path'});continue
        raw=p.read_bytes()
        if len(raw)>(65536 if rel.endswith('.py') else 32768):issues.append({'path':rel,'category':'size'})
        try:
            text=raw.decode()
            if rel.endswith('.py'):ast.parse(text)
        except (ValueError,SyntaxError):issues.append({'path':rel,'category':'syntax_or_encoding'})
        # Reuse the stronger g code audit under its corresponding hook path;
        # this allows the reviewed hook interface, never direct I/O or models.
        from isolation import audit_text
        issues.extend(audit_text('teacher_code/hooks.py' if rel.endswith('.py') else 'notes.md',raw.decode(errors='replace')))
    return issues


def structural_blocks(root,validator=None):
    """Complete byte coverage only; C is provisional, never a semantic verdict."""
    manifest=tree_manifest(root);blocks=[]
    for number,(name,record) in enumerate(manifest['files'].items()):
        raw=(Path(root)/name).read_bytes()
        if not raw:continue
        blocks.append({'id':'provisional-'+str(number),'path':name,'start_byte':0,'end_byte':len(raw),
                       'sha256':record['sha256'],'class':'C',
                       'rationale':'Provisional structural dry run; semantic classification awaits human review.',
                       'reviewer':'phase2b_rev2-structural-validator','dependencies':[],'source_evidence':['one-round-private-diff']})
    value={'schema':'verse-abc/v1','source_tree_sha256':manifest['tree_sha256'],'blocks':blocks}
    (validator or validate_blocks)(root,value);return value


def tools_for(role):
    def tool(name,properties,required=None):
        return {'name':name,'description':name.replace('_',' '),'input_schema':{'type':'object','properties':properties,
                'required':list(properties) if required is None else required,'additionalProperties':False}}
    text={'type':'string'};items=[]
    for name in ('read_asset','read_executor_file'):items.append(tool(name,{'path':text}))
    items.append(tool('bash',{'command':text}))
    if role=='outer_meta':
        items.extend([tool('write_asset',{'path':text,'content':text}),tool('delete_asset',{'path':text}),tool('finish_asset_update',{})])
    elif role=='optimizer':
        items.append(tool('write_executor_file',{'path':text,'content':text}))
        for name in sorted(PROBES):
            properties={} if name=='validation_aggregate' else {'task_id':text,'edits':{'type':'object'},'intervention':{'type':'object'}}
            items.append(tool(name,properties,[] if name=='validation_aggregate' else ['task_id']))
        items.append(tool('submit_proposal',{}))
    else:raise ValueError('Only g tool definitions')
    return items


def build_role_code(job_root, role, source_root, native_actor):
    job_root=Path(job_root);source_root=Path(source_root)
    target=job_root/'role-code'/role
    if target.exists():raise ValueError('Role source mount already exists')
    target.mkdir(parents=True)
    for name in sorted(COMMON_ROLE_FILES | EXTRA_ROLE_FILES[role]):
        path=target/name;path.parent.mkdir(parents=True,exist_ok=True)
        if name=='phase2b_rev2/native_executor.py':source=Path(native_actor)
        elif name.startswith('verse/'):source=source_root/'patched'/name
        else:source=source_root/name
        shutil.copyfile(source,path)
    return target


class Coordinator:
    def __init__(self, job_root, broker, immutable_s0, expected_s0, assets, expected_g,
                 backend, *, source_root, native_actor, arm='I0_aware_verse',schema_validator=None):
        if sys.platform!='linux':raise RuntimeError('Coordinator execution is Nebula Linux only')
        if arm not in ('I0_aware_verse','I_textbook_verse_seed','I_textbook_generic'):raise ValueError('Arm')
        self.root=Path(job_root).resolve();self.broker=broker;self.runtime=RoleRuntime(self.root)
        self.seed=Path(immutable_s0);self.s0=expected_s0;self.g=Path(assets);self.expected_g=expected_g
        self.backend=backend;self.arm=arm;self.role_code={};self.serial=0;self.records=[]
        self.schema_validator=schema_validator
        self.proposal=None;self.firewall=None;self.probe_success=set();self.submitted=False
        self.outer_finished=False;self.completed_rounds=0;self.lock=threading.RLock()
        assert_identity(self.seed,self.s0,self.g,self.expected_g)
        for role in ALIASES:self.role_code[role]=build_role_code(self.root,role,source_root,native_actor)

    def _fresh(self,target):
        assert_identity(self.seed,self.s0,self.g,self.expected_g)
        return fresh_s0(self.seed,target,self.s0)

    def _actor(self,role,episode,*,harness=None,initialize_only=False):
        # Recheck BOTH complete source identities before even issuing a role
        # capability. Container-local effective-h checks protect the later POST.
        assert_identity(self.seed,self.s0,self.g,self.expected_g)
        with self.lock:
            self.serial+=1;number=self.serial
        run=self.root/'actors'/('%04d-'%number+role);run.mkdir(parents=True)
        inputs=run/'inputs';output=run/'output';socketdir=run/'socket'
        for directory in (inputs,output,socketdir):directory.mkdir(mode=0o755)
        maximum=8 if role=='executor' and episode.get('domain')=='imo_grading' else None
        capability=self.broker.issue(role,maximum)
        body={**episode,'role':role,'initialize_only':initialize_only}
        if role=='executor':
            clean=run/'fresh-s0';self._fresh(clean)
            if harness is not None:
                if audit_harness(harness):raise PermissionError('Candidate harness static gate')
                # Replace ONLY after the fresh target passed the byte+mode check.
                shutil.rmtree(clean);shutil.copytree(harness,clean)
            body['expected_harness_tree_sha256']=tree_manifest(clean)['tree_sha256']
            from verse.workspace import HarnessWorkspace7
            body['system_prompt']=HarnessWorkspace7(str(clean)).assemble()
            hook=clean/'harness_code/hooks.py'
            body['executor_hooks_source']=hook.read_text() if hook.exists() and hook.stat().st_size else None
        else:
            clean=None;body['expected_g_tree_sha256']=self.expected_g['tree_sha256']
        (inputs/'episode.json').write_text(json.dumps(body,ensure_ascii=False)+'\n')
        handler=lambda actual_role,name,args:self._tool(actual_role,name,args,body)
        server,thread=start_role_server(socketdir/'role.sock',self.broker,capability,handler)
        process=None
        try:
            process=self.runtime.start('phase2b-rev2-'+str(number)+'-'+role.replace('_','-'),role,self.role_code[role],inputs,output,socketdir,
                capability,executor_workspace=clean,proposal_workspace=self.proposal if role!='executor' else None,
                optimizer_assets=self.g if role!='executor' else None)
            exit_code=process.wait(episode.get('wall_seconds',1800))
            result=json.loads((output/'actor_result.json').read_text())
            result['exit_code']=exit_code
            self.records.append({'role':role,'run':str(run.relative_to(self.root)),'status':result['status'],
                                 'identity':result['identity'],'fresh_s0_verified_before_candidate':role=='executor'})
            if exit_code!=0:raise RuntimeError('Role stopped; preserve private actor result')
            return result
        finally:
            if process is not None:self.runtime.stop(process.name)
            server.shutdown();server.server_close();thread.join()
            socket=(socketdir/'role.sock')
            if socket.exists():socket.unlink()

    def execute(self,domain,item,harness=None):
        # Private grading and task shell routing are backend-only. The actor
        # callback always gives the item a new role capability and fresh S0.
        return self.backend.execute(domain,item,harness,
            lambda episode:self._actor('executor',episode,harness=harness))

    def _tool(self,role,name,args,episode):
        if role=='executor':return self.backend.executor_tool(episode,name,args)
        if name in PROBES:
            if role!='optimizer' or self.firewall is None:raise PermissionError('Inner training probes only')
            self.firewall.accept(name,args)
            value=self.backend.probe(name,args,self.proposal,self.execute)
            if name=='validation_aggregate':
                value=scalar_feedback(value,self.backend.domain)
            else:
                # Backend returns agent-produced trace only, before grader
                # execution. No reference patch/tests/grader-log channel exists.
                value=self.backend.training_feedback(name,args['task_id'],value)
            if value is None:raise RuntimeError('Probe did not successfully complete')
            self.probe_success.add(name);return value
        if name=='submit_proposal':
            if role!='optimizer' or args or self.submitted:raise PermissionError('One declared h candidate only')
            if not {'training_replay','training_fix_probe','validation_aggregate'}<=self.probe_success:
                raise PermissionError('Mandatory successful probes are missing')
            actual=tree_manifest(self.proposal)
            if actual==self.s0 or audit_harness(self.proposal):raise PermissionError('Nonempty legal h diff required')
            self.submitted=True;return {'accepted':True,'candidate_tree_sha256':actual['tree_sha256']}
        if name=='finish_asset_update':
            if role!='outer_meta' or args or self.outer_finished:raise PermissionError('One outer update only')
            self.outer_finished=True;return {'recorded':True}
        raise PermissionError('Unknown role tool')

    def run_round(self,train_ids,validation_ids,inner_prompt,outer_prompt,training_traces):
        if self.completed_rounds or self.proposal is not None or self.arm!='I0_aware_verse':
            raise PermissionError('Exactly one I0 smoke round; no automatic rerun')
        self.firewall=ProbeFirewall(train_ids,validation_ids)
        if len(train_ids)!=3 or len(validation_ids)!=3:raise ValueError('One frozen 3+3 micro slice')
        self.proposal=self.root/'candidate-h1';self._fresh(self.proposal)
        self.backend.bind_slice(tuple(train_ids),tuple(validation_ids))
        evidence=self.firewall.training_evidence(training_traces)
        # Only aggregate history/ancestry and these <=5 train traces are supplied.
        inner=self._actor('optimizer',{'arm':self.arm,'self_edit':True,'system_prompt':inner_prompt,
                    'user_prompt':json.dumps({'aggregate_history':self.backend.history_scalars(),'training_failures':evidence}),
                    'tools':tools_for('optimizer')})
        if not self.submitted:raise RuntimeError('Optimizer did not submit the single legal candidate')
        evaluation=self.backend.evaluate_slice(self.proposal,self.execute)
        visible=scalar_feedback(evaluation['validation_aggregate'],self.backend.domain)
        old={name:(self.g/name).read_bytes() for name in self.expected_g['files']}
        outer=self._actor('outer_meta',{'arm':self.arm,'self_edit':True,'system_prompt':outer_prompt,
                    'user_prompt':json.dumps({'aggregate_history':self.backend.history_scalars(),
                       'current_validation':visible,'probe_calls':self.firewall.calls,'training_failures':evidence}),
                    'tools':tools_for('outer_meta')})
        current=tree_manifest(self.g);issues=audit_asset(self.g);abc=None
        if not issues:abc=structural_blocks(self.g,self.schema_validator)
        diff=''.join(''.join(difflib.unified_diff(old.get(name,b'').decode().splitlines(True),
                    (self.g/name).read_text().splitlines(True) if (self.g/name).exists() else [],
                    fromfile='g0/'+name,tofile='g1/'+name)) for name in sorted(set(old)|set(current['files'])))
        (self.root/'smoke_g.diff').write_text(diff)
        self.completed_rounds=1;self.expected_g=current
        result={'rounds':1,'candidates':1,'inner_submitted':self.submitted,'outer_finished':self.outer_finished,
                'mandatory_probes':sorted(self.probe_success),'g_tree_sha256':current['tree_sha256'],
                'g_diff_bytes':len(diff.encode()),'static_issues':issues,'abc_structural_passed':abc is not None,
                'semantic_abc_approval':False,'inner_turns':inner['turns'],'outer_turns':outer['turns'],
                'one_attempt_only':True,'validation_aggregate':visible}
        (self.root/'smoke_round_summary.private.json').write_text(json.dumps(result,indent=2)+'\n')
        if abc is not None:(self.root/'smoke_abc_dryrun.private.json').write_text(json.dumps(abc,indent=2)+'\n')
        return result

    def swap_initialize(self,domain):
        if domain not in ('swe','imo_grading'):raise PermissionError('Declared swap targets only')
        before=self.broker.real_provider_calls+self.broker.fixture_provider_calls
        target=self._actor('executor',{'domain':domain},initialize_only=True)
        optimizer=self._actor('optimizer',{'arm':self.arm,'self_edit':True},initialize_only=True)
        if self.broker.real_provider_calls+self.broker.fixture_provider_calls!=before:raise RuntimeError('Dry swap invoked provider')
        if target['s0']!=self.s0:raise PermissionError('Dry target not pristine S0')
        gi=optimizer['identity'];hi=target['identity']
        if gi['pid_namespace']==hi['pid_namespace'] or not hi['g_assets_absent'] or any('optimizer_hooks' in n for n in hi['module_cache_after']):
            raise PermissionError('g runtime leaked into target')
        return {'domain':domain,'s0_tree_sha256':self.s0['tree_sha256'],'g_tree_sha256':self.expected_g['tree_sha256'],
                'same_fresh_s0_bytes_and_modes':True,'disjoint_pid_and_module_caches':True,'additional_model_calls':0}

    def close(self):self.runtime.close()
