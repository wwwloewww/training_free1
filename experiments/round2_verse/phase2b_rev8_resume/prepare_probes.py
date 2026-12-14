"""Stage1 source/capability packaging; reads only nonsecret endpoint/locator."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import secrets
import shutil
import subprocess
from urllib.parse import urlsplit
from infra.oss import bucket,BUCKET,PREFIX
from .gate_policy import authorize_provider

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'


def main():
    raise PermissionError("Rev8 forbids new provider probes; use finalize_carry")
    ap=argparse.ArgumentParser();ap.add_argument('--run-id',required=True);ap.add_argument('--api-config',type=Path,required=True);a=ap.parse_args()
    assert a.run_id.startswith('verse-phase2b-rev8-resume-probes-') and not (WORK/'STOP_LOSS.json').exists()
    gate=WORK/'gates/2B-0.json';gate_sha=hashlib.sha256(gate.read_bytes()).hexdigest()
    config=ROOT/'experiments/round2_verse/phase2b_rev8_resume/config.json'
    authorize_provider(config,'2B-1',{'2B-0':gate},{'2B-0':gate_sha})
    route=json.loads(a.api_config.read_text());assert route['provider']=='bailian' and route['credential']['type']=='macos_keychain' and 'key' not in route
    parsed=urlsplit(route['base_url']);assert parsed.scheme=='https' and parsed.hostname.endswith('.aliyuncs.com') and not parsed.username and not parsed.query
    old=WORK/'verse-phase2b-rev8-resume-zero-architecture-20261214-v1';run=WORK/a.run_id;assert not run.exists();bundle=run/'bundle';bundle.mkdir(parents=True,mode=0o700)
    manifest=json.loads((old/'bundle/source-manifest.json').read_text())
    for n in ('actor.py','runtime.py','coordinator.py','pid_isolation.py','budget.py','broker.py','codec.py','codec_core.py','gate_policy.py','imo_domain.py','visibility.py','config.json','native_streaming.py','model_policy.py','epoch_budget.py','scheduler.py','carry_policy.py','carry_over_decision.json'):
        assert hashlib.sha256((config.parent/n).read_bytes()).hexdigest()==manifest['files']['phase2b_rev8_resume/'+n], 'Untested source change: '+n
    for name,sha in manifest['files'].items():
        src=old/'bundle'/name;assert hashlib.sha256(src.read_bytes()).hexdigest()==sha
        target=bundle/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(src,target)
    target=bundle/'phase2b_rev8_resume';shutil.rmtree(target);shutil.copytree(config.parent,target,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    # Generated native actor remains the exact audited extraction if later
    # evaluators need it; this stage does not execute any benchmark.
    shutil.copyfile(old/'bundle/phase2b_rev8_resume/native_executor.py',target/'native_executor.py')
    (bundle/'worker.py').write_text('from phase2b_rev8_resume.provider_worker import main\nraise SystemExit(main())\n')
    (bundle/'gates').mkdir();shutil.copyfile(gate,bundle/'gates/2B-0.json')
    transfer=json.loads((old/'bundle/private-transfer.json').read_text());store=bucket();prefix=PREFIX+'round2_verse/phase2b_rev8_resume/'+a.run_id+'/'
    def sign(method,suffix,ctype=None):return store.sign_url(method,prefix+suffix,7*86400,headers={'Content-Type':ctype} if ctype else None)
    transfer['report_put']=sign('PUT','setup-report.json','application/json')
    nonce=secrets.token_hex(16)
    private={'mode':'phase2b_rev8_resume_provider_probes','stage':'2B-1','model_calls_allowed':True,'run_id':a.run_id,'base_url':route['base_url'],
       'expected_gate_hashes':{'2B-0':gate_sha},'credential_nonce':nonce,'envelope_get':sign('GET','credential-envelope.json'),
       'envelope_receipt_get':sign('GET','credential-envelope-CLI.json'),
       'status_put':sign('PUT','status.json','application/json'),'results_put':sign('PUT','results.tar.gz','application/octet-stream')}
    # Keep prior actualPhase2B spending within the unchanged20M/substage fuse.
    sealed=WORK.parent/'phase2b_rev6/verse-phase2b-rev6-probes-20261213-v1'
    prior_receipt=json.loads((sealed/'cli_verified_receipt.json').read_text());prior_index=json.loads((sealed/'verified_archive_member_sha256.json').read_text())
    prior_member=prior_index['output/production-ledger.sqlite'];assert prior_receipt['sha256']=='064228bff7acfa55bb34ead6ac5b78c0c8a986ec437582d1efa512eace619841' and prior_receipt['all_member_sha256_verified']
    private['prior_ledger']={'archive_get':store.sign_url('GET',prior_receipt['object_key'],7*86400),'sha256':prior_receipt['sha256'],'bytes':prior_receipt['bytes'],
        'member':'output/production-ledger.sqlite','member_sha256':prior_member['sha256'],'member_bytes':prior_member['bytes'],'expected_prior_calls':885,'expected_prior_tokens':1974025,'coach_members':{name:{'sha256':prior_index[name]['sha256'],'bytes':prior_index[name]['bytes']} for name in ('output/provider_probes.private.json','output/model-1/result/probe_summary.json')}}
    for name,data in [('private-transfer.json',transfer),('private-probes.json',private)]:
        p=bundle/name;p.write_text(json.dumps(data));p.chmod(0o600)
    for p in bundle.rglob('*.py'):ast.parse(p.read_text(),filename=str(p))
    files={str(p.relative_to(bundle)):hashlib.sha256(p.read_bytes()).hexdigest() for p in bundle.rglob('*') if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}
    frozen={'baseline_commit':'eeab775c88f4d69906ea7058554dd1712c4886eb','mode':private['mode'],'files':files,'scope':'Metered synthetic provider probes only; zero benchmark/sealed access; credentials only in RAM after Gate0'}
    (bundle/'source-manifest.json').write_text(json.dumps(frozen,indent=2)+'\n')
    plan={'run_id':a.run_id,'mode':private['mode'],'stage':'2B-1','project':'nebula_trial','queue':'nebula_dev','cpu':12,'gpu':0,'memory_mb':24576,
        'bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','source_manifest':frozen,'credential_envelope_key':prefix+'credential-envelope.json','credential_envelope_receipt_key':prefix+'credential-envelope-CLI.json','credential_nonce':nonce,'prior_gate_sha256':gate_sha}
    (run/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    (run/'credential-locator.json').write_text(json.dumps({'api_config_path':str(a.api_config.resolve()),'credential':route['credential']}));(run/'credential-locator.json').chmod(0o600)
    print(json.dumps({'prepared':True,'run_id':a.run_id,'Gate0_verified':True,'plaintext_model_key_read':False,'provider_credentials_in_bundle':False}))


if __name__=='__main__':main()
