"""Compose exact runtime evidence with the independently tested policy delta."""
from pathlib import Path
import copy
import hashlib
import json
import shutil

ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).parent;WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def read(p):return json.loads(p.read_text())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v):p.write_text(json.dumps(v,indent=2)+'\n')

def main():
    runtime=WORK/'verse-phase2b-rev8-resume-zero-architecture-20261214-v2'
    policy=WORK/'verse-phase2b-rev8-resume-approved-budget-20261214-v1'
    oldpath=WORK/'gates/2B-0.json';oldraw=oldpath.read_bytes();old=read(oldpath);assert old['status']=='passed'
    for run in (runtime,policy):
        status=read(run/'latest-status.json');proof=read(run/'cli_verified_receipt.json')
        assert status['terminal'] and status['exit_code']==0 and proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified']
    proof=read(policy/'cli_verified_receipt.json');index=read(policy/'verified_archive_member_sha256.json')
    preflight=policy/'verified_metadata/approved_budget_preflight.json';data=preflight.read_bytes()
    assert index['output/approved_budget_preflight.json']=={'type':'file','sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
    tested=json.loads(data);assert tested['status']=='passed' and tested['tests_passed']==7 and all(t['passed'] for t in tested['tests'])
    assert tested['global_limit']==20000000 and tested['subcaps']=={'2B-0':0,'2B-1':4000000,'2B-2':13000000,'2B-3':11000000}
    assert tested['production_new_calls']==0 and tested['permanent_unknown_reserved_tokens']==300000
    candidate=HERE/'approved_policy_candidate';approval=candidate/'approved_budget_policy.json';assert sha(approval)==tested['approval_sha256']==sha(PUBLIC/'approved_budget_policy.json')
    manifest=read(policy/'plan.json')['source_manifest']['files'];overrides={}
    for name in ('config.json','gate_policy.py','epoch_budget.py','approved_policy_migration.py','approved_budget_policy.json'):
        expected=manifest['phase2b_rev8_resume/'+name];assert sha(candidate/name)==expected
        overrides[name]=expected
    for name in ('codec.py','codec_core.py','native_streaming.py','broker.py','budget.py','model_policy.py','scheduler.py'):
        assert (candidate/name).read_bytes()==(HERE/name).read_bytes()==(runtime/'bundle/phase2b_rev8_resume'/name).read_bytes()
    # The runtime tests stay attached to their exact original policy fingerprint.
    # Only these explicitly tested deltas are eligible for the composed gate.
    expected_gate=(HERE/'gate_policy.py').read_text().replace("'2B-2': 5000000","'2B-2': 13000000").replace("'private_engine_reaping_stress_and_original256_role'},","'private_engine_reaping_stress_and_original256_role','approved13M_policy_fuse_and_historical_copy_migration'},")
    assert expected_gate==(candidate/'gate_policy.py').read_text()
    expected_epoch=(HERE/'epoch_budget.py').read_text().replace('        self.total=Phase2BBudget(path,simulation_only=simulation_only,fixture_limit=fixture_limit)',"        if not simulation_only:\n            from .approved_policy_migration import migrate_approved_copy\n            self.policy_migration=migrate_approved_copy(self.path)\n        self.total=Phase2BBudget(path,simulation_only=simulation_only,fixture_limit=fixture_limit)")
    assert expected_epoch==(candidate/'epoch_budget.py').read_text()
    before=read(HERE/'config.json');expected_config=copy.deepcopy(before);expected_config['substage_token_caps']['2B-2']=13000000;expected_config['approved_budget_policy_sha256']=sha(approval)
    assert expected_config==read(candidate/'config.json') and sha(candidate/'config.json')==tested['config_sha256']
    preserved=WORK/'gates/2B-0.runtime_5M.json';assert not preserved.exists();preserved.write_bytes(oldraw)
    for name in overrides:shutil.copyfile(candidate/name,HERE/name)
    new=copy.deepcopy(old);new.update(config_sha256=sha(HERE/'config.json'),
        qualification_basis='composite: exact150 runtime regressions+real256 image/reaper gate under preserved5M fingerprint, plus approved13M policy/migration seven-case zero-model gate; no claim of retesting unrelated runtime with new config',
        runtime_gate_original_sha256=hashlib.sha256(oldraw).hexdigest(),runtime_gate_original_config_sha256=old['config_sha256'],
        approved_policy_archive_sha256=proof['sha256'],approved_budget_policy_sha256=sha(approval),approved_policy_checks_passed=7,
        approved_policy_tested_source_overrides=overrides,source_delta_restricted_and_verified=True)
    new['criteria']['approved13M_policy_fuse_and_historical_copy_migration']=True
    # Validate exact criteria without using an already-imported stale policy module.
    import ast
    tree=ast.parse((HERE/'gate_policy.py').read_text());criteria=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='CRITERIA' for t in n.targets))
    assert set(new['criteria'])==criteria['2B-0'] and all(new['criteria'].values())
    write(oldpath,new);write(WORK/'approved_policy_source_overrides.json',{'files':overrides,'proof_archive_sha256':proof['sha256'],'approval_sha256':sha(approval),'runtime_gate_preserved_sha256':hashlib.sha256(oldraw).hexdigest()})
    (PUBLIC/'approved_budget_preflight.json').write_bytes(data)
    acceptance=read(PUBLIC/'phase2b_acceptance.json');acceptance.update(gate0=new,approved_budget_policy_sha256=sha(approval),current_substage_caps=tested['subcaps'],global_hard_limit=20000000,model_API_key_read=False,real_model_calls=0,api_tokens=0)
    write(PUBLIC/'phase2b_acceptance.json',acceptance)
    budget=read(PUBLIC/'budget_preflight.json');budget.update(status='approved_and_zero_token_policy_verified',approved_stage2_cap=13000000,remaining_stage2_tokens=9358530,global_cap=20000000,new_Stage2_request_sent=False,original_gate_receipt_preserved=True,approval_sha256=sha(approval));write(PUBLIC/'budget_preflight.json',budget)
    write(PUBLIC/'approved_policy_gate_composition.json',{'status':'passed','old_runtime_gate_sha256':hashlib.sha256(oldraw).hexdigest(),'old_runtime_config_sha256':old['config_sha256'],'new_config_sha256':new['config_sha256'],'policy_worker_archive_sha256':proof['sha256'],'source_overrides':overrides,'five_core_byte_values_unchanged':True,'original150_runtime_tests_preserved_and_not_misrepresented_as_reexecuted13M_tests':True,'additional_real_image_execs':256,'approved_policy_checks':7,'new_model_calls':0})
    print(json.dumps({'approved_policy_activated':True,'Gate0_composite':'passed','stage2_cap':13000000,'global_cap':20000000,'model_calls':0}))

if __name__=='__main__':main()
