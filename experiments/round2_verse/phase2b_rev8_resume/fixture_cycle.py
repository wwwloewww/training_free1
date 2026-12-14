"""One complete synthetic two-rail round in actual rootless role containers.

Fixture text never derives from benchmark tasks. All provider usage below is
synthetic and uses its own small SQLite ledger; real API usage remains zero.
"""
from pathlib import Path
import hashlib
import json
import os
import sys
from isolation import tree_manifest
from .broker import Phase2BBroker
from .budget import Phase2BBudget
from .coordinator import Coordinator
from .schema_validation import validate_in_cpu
from .pid_isolation import overlapping_pairs


class FixtureBackend:
    domain='imo_grading'
    def __init__(self):self.train=();self.val=();self.executions=[]
    def bind_slice(self,train,val):self.train=train;self.val=val
    def history_scalars(self):return [{'generation':0,'training_accuracy':0.0,'validation_accuracy':0.0}]
    def executor_tool(self,episode,name,args):raise PermissionError('IMO fixture has no task shell')
    def execute(self,domain,item,harness,actor):
        if domain!=self.domain or item not in self.train+self.val:raise PermissionError('Fixture slice')
        result=actor({'domain':domain,'task_view':{'problem':'Synthetic exercise.','solution':'Synthetic solution.',
            'grading_guidelines':'Use the supplied discrete contract.','student_answer':'Synthetic response.',
            'output_contract':'Return exactly one label: incorrect, partial, almost, correct.'}})
        self.executions.append({'role':'executor','item':item,'actor_identity':result['identity']})
        if result['status']!='completed' or result['answer']!='partial':raise RuntimeError('Synthetic h transport failed')
        return {'agent_answer':result['answer'],'completed':True,'passed':True}
    def probe(self,name,args,harness,execute):
        if name=='validation_aggregate':
            results=[execute(self.domain,item,harness) for item in self.val]
            if len(results)!=3 or not all(r['completed'] for r in results):raise RuntimeError('Fixture val failed')
            return {'exact_label_accuracy':1.0,'valid_label_rate':1.0,'normalized_MAE':0.0}
        return execute(self.domain,args['task_id'],harness)
    def training_feedback(self,name,item,value):
        if item not in self.train or not value['completed']:raise PermissionError('Training-only agent result')
        return {'completed':True,'agent_trace':value['agent_answer']}
    def evaluate_slice(self,harness,execute):
        for item in self.train+self.val:execute(self.domain,item,harness)
        return {'validation_aggregate':{'exact_label_accuracy':1.0,'valid_label_rate':1.0,'normalized_MAE':0.0}}


def provider(body):
    if body['model']=='qwen3.6-plus-2026-04-02':text='partial'
    else:
        system=body['messages'][0]['content'];calls=[]
        if 'FIXTURE_OUTER' in system:
            calls=[('write_asset',{'path':'teacher_code/hooks.py','content':'class Hooks(BaseHooks):\n    def system_prompt(self, base):\n        return base + "\\nUse the existing evidence carefully."\n'}),('finish_asset_update',{})]
        elif 'FIXTURE_INNER' in system:
            completed=(len(body['messages'])-2)//2
            actions=[('write_executor_file',{'path':'workflow.md','content':'Check the supplied contract before finalizing.\n'}),
                     ('training_replay',{'task_id':'fixture-train-0'}),
                     ('training_fix_probe',{'task_id':'fixture-train-0'}),
                     ('validation_aggregate',{}),('submit_proposal',{})]
            if not 0<=completed<len(actions):raise RuntimeError('Unexpected fixture step; never retry')
            calls=[actions[completed]]
        else:raise PermissionError('Unexpected fixture system')
        native=[{'id':('inner-'+str(completed) if 'FIXTURE_INNER' in system else 'fixture-'+str(i)),'type':'function','function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}} for i,(name,args) in enumerate(calls)]
        return {'choices':[{'finish_reason':'tool_calls','message':{'role':'assistant','content':None,'tool_calls':native,'reasoning_content':'fixture reasoning\n完整'}}],
                'usage':{'prompt_tokens':11,'completion_tokens':7,'total_tokens':18}}
    return {'choices':[{'finish_reason':'stop','message':{'role':'assistant','content':text}}],
            'usage':{'prompt_tokens':11,'completion_tokens':7,'total_tokens':18}}



provider.synthetic_fixture=True


def main():
    if sys.platform!='linux' or os.geteuid()!=0:raise RuntimeError('Trusted Nebula worker required')
    root=Path.cwd();out=root/'output';job=out/'g0';job.mkdir(mode=0o755)
    (job/'engine-config.json').write_bytes((root/'engine-config.json').read_bytes())
    # Use the SAME real pinned blank S0 construction as Phase2A. Execution is
    # in an offline container; the controller does not import the native driver.
    from remote_tests import offline
    seed=job/'immutable-s0';seed.mkdir(mode=0o777);seed.chmod(0o777)
    engine=json.loads((root/'engine-config.json').read_text())
    os.chown(seed,engine['container_host_uid'],engine['container_host_gid'])
    program='from verse.workspace import HarnessWorkspace7;from verse.runtime.executor import BASE_PROMPT;HarnessWorkspace7("/s0").init_blank(BASE_PROMPT)'
    result=offline(['-c',program],[(root,'/code','ro'),(seed,'/s0','rw')],env=['PYTHONPATH=/code/patched'],timeout=180)
    (out/'phase2b_rev8_resume-s0-init.stdout.txt').write_text(result.stdout);(out/'phase2b_rev8_resume-s0-init.stderr.txt').write_text(result.stderr)
    if result.returncode!=0:raise RuntimeError('Pinned S0 initialization failed')
    expected=json.loads((root/'frozen-s0-manifest.json').read_text())
    if tree_manifest(seed)!=expected:raise PermissionError('Native S0 identity differs from frozen Phase2A bytes/modes')
    g=job/'g-assets';(g/'teacher_code').mkdir(parents=True);(g/'skills').mkdir()
    for name in ('prompt.md','search.md','notes.md','teacher_code/hooks.py'):(g/name).write_text('')
    original_g=tree_manifest(g);ledger=Phase2BBudget(job/'fixture-ledger.sqlite',simulation_only=True,fixture_limit=100000)
    config=json.loads((root/'phase2b_rev8_resume/config.json').read_text())
    broker=Phase2BBroker(ledger,'2B-0',config,synthetic_provider=provider,synthetic_request_bound=100)
    backend=FixtureBackend();coordinator=Coordinator(job,broker,seed,expected,g,original_g,backend,
        source_root=root,native_actor=root/'phase2b_rev8_resume/native_executor.py',
        schema_validator=lambda asset,manifest:validate_in_cpu(root,asset,manifest))
    try:
        # Exercise the ACTUAL coordinator entry, not only a detached helper.
        # Every byte/mode/g mismatch must stop before a role capability or a
        # synthetic provider call can be allocated.
        memory=seed/'memory.md';note=g/'notes.md';original_memory=memory.read_bytes();original_mode=memory.stat().st_mode&0o777
        guards=[]
        for kind in ('S0_byte','S0_mode','g_byte'):
            if kind=='S0_byte':memory.write_bytes(original_memory+b'controlled tamper')
            elif kind=='S0_mode':memory.chmod(0o600)
            else:note.write_text('controlled g mismatch')
            before=broker.fixture_provider_calls
            try:
                coordinator._actor('executor',{'domain':'imo_grading'})
            except PermissionError:pass
            else:raise RuntimeError('Pre-call integrity guard accepted tampering')
            finally:
                memory.write_bytes(original_memory);memory.chmod(original_mode);note.write_text('')
            if broker.fixture_provider_calls!=before or coordinator.serial!=0 or ledger.export()['events']:
                raise RuntimeError('Tamper guard allocated an actor or provider request')
            guards.append({'case':kind,'stopped_before_provider_and_capability':True})
        if tree_manifest(seed)!=expected or tree_manifest(g)!=original_g:raise RuntimeError('Negative test did not restore fixture identity')
        (out/'s0_integrity_pre_call.json').write_text(json.dumps({'passed':True,'cases':guards,'model_api_calls':0,'api_tokens':0},indent=2)+'\n')
        summary=coordinator.run_round(['fixture-train-'+str(i) for i in range(3)],['fixture-val-'+str(i) for i in range(3)],
                    'FIXTURE_INNER: Exercise the provided scoped tools.',
                    'FIXTURE_OUTER: Record one general process improvement.',{'fixture-train-0':'Synthetic failed agent attempt.'})
        if not summary['inner_submitted'] or not summary['outer_finished'] or summary['g_diff_bytes']==0 or summary['static_issues'] or not summary['abc_structural_passed']:
            raise RuntimeError('Full fixture cycle acceptance failed')
        swaps=[coordinator.swap_initialize(domain) for domain in ('swe','imo_grading')]
        roles=coordinator.records
        pairs=overlapping_pairs(roles,coordinator.host_pid_namespace)
        if len(pairs)<7:raise PermissionError('Missing actual optimizer/probe or concurrent-swap overlap')
        (out/'PID_isolation.json').write_text(json.dumps({'passed':True,'host_pid_namespace':coordinator.host_pid_namespace,'roles':roles,'overlapping_g_h_pairs':pairs,'all_roles_private_pid1_only':True},indent=2)+'\n')
        if not all(all(r['identity']['protected_paths_absent'].values()) for r in roles if r['role']!='executor'):
            raise PermissionError('Protected g path visible')
        if broker.real_provider_calls or ledger.export()['unknown_requests']:raise RuntimeError('Fixture usage classification failed')
        if broker.fixture_provider_calls!=17:raise RuntimeError('Unexpected synthetic call count')
        # Explicit negative isolation acceptance after the real0400 UID fix.
        # Every actual g/h actor tried opening both private paths; all mounts
        # must omit them despite the actor sharing the mapped filesystem UID.
        negative=[]
        for record in roles:
            identity=record['identity']
            if not identity['no_private_imo_mounts'] or any(not x['absent'] or x['read_succeeded'] for x in identity['private_imo_paths'].values()):
                raise PermissionError('UID fix exposed private IMO input to a role')
            negative.append({'role':record['role'],'no_private_imo_mounts':True,'private_paths':identity['private_imo_paths']})
        if not {'executor','optimizer','outer_meta'}<={r['role'] for r in negative}:raise RuntimeError('Both rails were not exercised')
        (out/'UID_negative_isolation.json').write_text(json.dumps({'passed':True,'test':'test_UID_fix_does_not_mount_or_expose_private_IMO_to_g_or_h',
            'real_role_containers_checked':len(negative),'roles':negative,'CSV_mode':'0400','sealed_partition_restored':False,
            'model_api_calls':0,'api_tokens':0},indent=2)+'\n')
        result={'passed':True,'actual_rootless_podman_crun':True,'full_one_round_fixture':summary,'dry_swaps':swaps,
                'private_role_records':roles,'fixture_provider_calls':broker.fixture_provider_calls,
                'model_api_calls':0,'api_tokens':0,'fixture_usage':ledger.export(),
                's0_tree_sha256':expected['tree_sha256'],'role_sources_disjoint':True,'private_grader_not_mounted':True}
        (out/'phase2b_rev8_resume_dual_rail_fixture.json').write_text(json.dumps(result,indent=2)+'\n')
    finally:
        coordinator.close();ledger.db.close()
    print(json.dumps({'full_fixture_round_passed':True,'dry_swaps':2,'real_model_calls':0,'api_tokens':0}),flush=True)


if __name__=='__main__':main()
