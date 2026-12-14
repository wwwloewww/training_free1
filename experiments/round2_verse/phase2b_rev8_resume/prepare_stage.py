"""Mac metadata/capability packaging only; no key, task data, images or grading."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import secrets
import shutil
from urllib.parse import urlsplit
from infra.oss import bucket,BUCKET,PREFIX
from .gate_policy import authorize_provider,STAGES
from .model_policy import load_solver_lock

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';HERE=Path(__file__).parent


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--stage',choices=['2B-2','2B-3'],required=True);ap.add_argument('--run-id',required=True);ap.add_argument('--prior-run-dir',type=Path,required=True);ap.add_argument('--api-config',type=Path,required=True);a=ap.parse_args()
    assert not (WORK/'STOP_LOSS.json').exists() and a.run_id.startswith('verse-phase2b-rev8-resume-')
    run=WORK/a.run_id;assert not run.exists() and a.prior_run_dir.resolve().parent==WORK.resolve()
    tested=WORK/'verse-phase2b-rev8-resume-zero-architecture-20261214-v2'
    tested_manifest=json.loads((tested/'bundle/source-manifest.json').read_text())['files']
    overlay=json.loads((WORK/'approved_policy_source_overrides.json').read_text())
    approved=json.loads((ROOT/'results/round2_verse/phase2b_rev8_resume/approved_budget_preflight.json').read_text())
    assert approved['status']=='passed' and approved['tests_passed']==7 and approved['global_limit']==20000000 and approved['subcaps']['2B-2']==13000000
    for name,expected_sha in overlay['files'].items():assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==expected_sha

    for name in ('actor.py','runtime.py','coordinator.py','pid_isolation.py','budget.py','broker.py','codec.py','codec_core.py','gate_policy.py','imo_domain.py','visibility.py','config.json','native_streaming.py','g_loader.py','prompts.py','schema_validation.py','model_policy.py','epoch_budget.py','scheduler.py','carry_policy.py','carry_over_decision.json','status_state.py','task_cache.py','experiment_backend.py','experiment_worker.py','provider_worker.py','full_carry_evidence.json','engine_ns_runtime.py','lifecycle_health.py'):
        expected_core=overlay['files'].get(name,tested_manifest.get('phase2b_rev8_resume/'+name))
        assert hashlib.sha256((HERE/name).read_bytes()).hexdigest()==expected_core,'Untested runtime core change: '+name
    assert hashlib.sha256((a.prior_run_dir/'bundle/phase2b_rev8_resume/native_executor.py').read_bytes()).hexdigest()==tested_manifest['phase2b_rev8_resume/native_executor.py']
    expected={stage:hashlib.sha256((WORK/'gates'/(stage+'.json')).read_bytes()).hexdigest() for stage in STAGES[:STAGES.index(a.stage)]}
    authorize_provider(HERE/'config.json',a.stage,{s:WORK/'gates'/(s+'.json') for s in expected},expected)
    solver_lock=load_solver_lock({'gate_files':{'2B-1':WORK/'gates/2B-1.json'},'expected_gate_hashes':{'2B-1':expected['2B-1']}})
    prior=json.loads((a.prior_run_dir/'plan.json').read_text());status=json.loads((a.prior_run_dir/'latest-status.json').read_text());receipt=json.loads((a.prior_run_dir/'cli_verified_receipt.json').read_text());members=json.loads((a.prior_run_dir/'verified_archive_member_sha256.json').read_text())
    assert prior['stage']==('2B-0' if a.stage=='2B-2' else '2B-2') and status['terminal'] and status['exit_code']==0
    assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified'] and receipt['sha256']==status['artifact']['sha256']
    ledger_reference=json.loads((WORK/'historical_ledger_reference.json').read_text()) if a.stage=='2B-2' else {'archive_key':prior['results_key'],'sha256':receipt['sha256'],'bytes':receipt['bytes'],'member':members['output/production-ledger.sqlite']}
    ledger_member=ledger_reference['member'];assert ledger_member['type']=='file'
    route=json.loads(a.api_config.read_text());assert route['provider']=='bailian' and route['credential']['type']=='macos_keychain' and 'key' not in route
    parsed=urlsplit(route['base_url']);assert parsed.scheme=='https' and parsed.hostname.endswith('.aliyuncs.com') and not parsed.username and not parsed.query
    bundle=run/'bundle';bundle.mkdir(parents=True,mode=0o700)
    for name,sha in prior['source_manifest']['files'].items():
        p=a.prior_run_dir/'bundle'/name;assert hashlib.sha256(p.read_bytes()).hexdigest()==sha
        q=bundle/name;q.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(p,q)
    shutil.rmtree(bundle/'phase2b_rev8_resume');shutil.copytree(HERE,bundle/'phase2b_rev8_resume',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    shutil.copyfile(a.prior_run_dir/'bundle/phase2b_rev8_resume/native_executor.py',bundle/'phase2b_rev8_resume/native_executor.py')
    (bundle/'worker.py').write_text('from phase2b_rev8_resume.experiment_worker import main\nraise SystemExit(main())\n')
    (bundle/'gates').mkdir(exist_ok=True)
    for s in expected:shutil.copyfile(WORK/'gates'/(s+'.json'),bundle/'gates'/(s+'.json'))
    for source,target in [('future_swe_slice_plan.json','swe_slice_plan.json'),('future_swe_source_plan.json','swe_source_plan.json'),('future_imo_calibration_plan.json','imo_calibration_plan.json')]:shutil.copyfile(WORK/source,bundle/target)
    shutil.copyfile(HERE/'micro_prompt_contracts.json',bundle/'micro_prompt_contracts.json')
    source=json.loads((bundle/'swe_source_plan.json').read_text());slices=json.loads((bundle/'swe_slice_plan.json').read_text())
    chosen=slices['validation10_case_ids'] if a.stage=='2B-2' else slices['initial_train3_case_ids']+slices['fallback_order_case_ids']+slices['micro_validation3_case_ids']
    chosen=list(dict.fromkeys(chosen));assert all(source['cases'][i]['role'] in ('train','val') for i in chosen)
    store=bucket();prefix=PREFIX+'round2_verse/phase2b_rev8_resume/'+a.run_id+'/'
    def own(method,name,ctype=None):return store.sign_url(method,prefix+name,7*86400,headers={'Content-Type':ctype} if ctype else None)
    def old(key):assert key.startswith(PREFIX);return store.sign_url('GET',key,7*86400)
    transfer=json.loads((a.prior_run_dir/'bundle/private-transfer.json').read_text());transfer['report_put']=own('PUT','setup-report.json','application/json')
    nonce=secrets.token_hex(16)
    private={'mode':'phase2b_rev8_resume_metered_experiment','stage':a.stage,'model_calls_allowed':True,'run_id':a.run_id,'base_url':route['base_url'],
        'expected_gate_hashes':expected,'credential_nonce':nonce,'envelope_get':own('GET','credential-envelope.json'),'envelope_receipt_get':own('GET','credential-envelope-CLI.json'),
        'status_put':own('PUT','status.json','application/json'),'results_put':own('PUT','results.tar.gz','application/octet-stream'),
        'record_archives_get':{source['cases'][i]['record_archive']['object_key']:old(source['cases'][i]['record_archive']['object_key']) for i in chosen},
        'image_get':{i:old(PREFIX+source['cases'][i]['image_cache']['object_suffix']) for i in chosen},
        'prepared_inputs_get':old(json.loads((WORK/'imo_input_restore_plan.json').read_text())['source_archive']['object_key']),
        'prior_ledger':{'archive_get':old(ledger_reference['archive_key']),'sha256':ledger_reference['sha256'],'bytes':ledger_reference['bytes'],
          'member':'output/production-ledger.sqlite','member_sha256':ledger_member['sha256'],'member_bytes':ledger_member['bytes']}}
    for name,value in [('private-transfer.json',transfer),('private-probes.json',private)]:
        p=bundle/name;p.write_text(json.dumps(value));p.chmod(0o600)
    for p in bundle.rglob('*.py'):ast.parse(p.read_text(),filename=str(p))
    files={str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.rglob('*') if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}
    manifest={'baseline_commit':'2a7260bc345b6767bff417b8e65f24f223eb0986','mode':private['mode'],'files':files,'scope':'Explicit current-stage workload only, exact prior ledger carry, no sealed access or image prefetch'}
    (bundle/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    plan={'run_id':a.run_id,'mode':private['mode'],'stage':a.stage,'project':'nebula_trial','queue':'nebula_dev','cpu':12,'gpu':0,'memory_mb':24576,
       'bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','source_manifest':manifest,
       'credential_envelope_key':prefix+'credential-envelope.json','credential_envelope_receipt_key':prefix+'credential-envelope-CLI.json','credential_nonce':nonce,'expected_gate_hashes':expected,
       'locked_executor':solver_lock['model'],'locked_response_model_id':solver_lock['response_model_id'],'prior_ledger_archive_sha256':ledger_reference['sha256'],'prior_ledger_member_sha256':ledger_member['sha256'],'image_prefetch_authorized':False}
    (run/'plan.json').write_text(json.dumps(plan,indent=2)+'\n');p=run/'credential-locator.json';p.write_text(json.dumps({'api_config_path':str(a.api_config),'credential':route['credential']}));p.chmod(0o600)
    print(json.dumps({'stage_prepared':a.stage,'all_prior_gates_verified':True,'prior_ledger_exact_archive_SHA':ledger_reference['sha256'],'raw_data_images_or_model_credentials_read':False}))


if __name__=='__main__':main()
