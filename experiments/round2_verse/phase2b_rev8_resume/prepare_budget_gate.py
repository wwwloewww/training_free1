"""Mac source/AST/signing only for the approved policy's zero-token CPU gate."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import shutil
from infra.oss import BUCKET,PREFIX,bucket

ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).parent;WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-id',required=True);a=ap.parse_args();assert a.run_id.startswith('verse-phase2b-rev8-resume-approved-budget-')
    r=WORK/a.run_id;assert not r.exists();b=r/'bundle';b.mkdir(parents=True,mode=0o700);module=b/'phase2b_rev8_resume';module.mkdir()
    candidate=HERE/'approved_policy_candidate';shutil.copyfile(HERE/'broker.py',candidate/'broker.py')
    for f in candidate.iterdir():
        if f.is_file():shutil.copyfile(f,module/f.name)
    for name in ('approved_policy_preflight.py','budget_policy_worker.py'):shutil.copyfile(HERE/name,module/name)
    shutil.copyfile(ROOT/'experiments/round2_verse/evidence.py',b/'evidence.py')
    (b/'worker.py').write_text('from phase2b_rev8_resume.budget_policy_worker import main\nraise SystemExit(main())\n')
    (b/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}})+'\n')
    store=bucket();prefix=PREFIX+'round2_verse/phase2b_rev8_resume/'+a.run_id+'/'
    own=lambda name,ctype:store.sign_url('PUT',prefix+name,86400,headers={'Content-Type':ctype})
    ref=json.loads((WORK/'historical_ledger_reference.json').read_text());approval=(candidate/'approved_budget_policy.json').read_bytes()
    cfg={'mode':'approved13M_budget_zero_token_gate','model_calls_allowed':False,'hard_token_budget':0,'status_put':own('status.json','application/json'),'results_put':own('results.tar.gz','application/octet-stream'),
         'prior_ledger':{'archive_get':store.sign_url('GET',ref['archive_key'],86400),'sha256':ref['sha256'],'bytes':ref['bytes'],'member':'output/production-ledger.sqlite','member_sha256':ref['member']['sha256'],'member_bytes':ref['member']['bytes']}}
    f=b/'private-offline.json';f.write_text(json.dumps(cfg));f.chmod(0o600)
    for f in b.rglob('*.py'):ast.parse(f.read_text(),filename=str(f))
    manifest={'baseline_commit':'2a7260bc345b6767bff417b8e65f24f223eb0986','mode':cfg['mode'],'approval_sha256':hashlib.sha256(approval).hexdigest(),'scope':'approved13M policy fingerprint and strict verified historical-copy migration; separate synthetic fuses; no model or benchmark calls',
              'files':{str(f.relative_to(b)):hashlib.sha256(f.read_bytes()).hexdigest() for f in b.rglob('*') if f.is_file() and not f.name.startswith('private-')}}
    (b/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    plan={'run_id':a.run_id,'mode':cfg['mode'],'stage':'2B-0','project':'nebula_trial','queue':'nebula_dev','cpu':12,'gpu':0,'memory_mb':24576,'algo_name':'pytorch260','bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','model_calls_authorized':False,'source_manifest':manifest,'approval_sha256':hashlib.sha256(approval).hexdigest()}
    (r/'plan.json').write_text(json.dumps(plan,indent=2)+'\n');print(json.dumps({'prepared':True,'run_id':a.run_id,'model_keys_read':False,'model_api_calls':0,'budget_approval_sha256':plan['approval_sha256']}))

if __name__=='__main__':main()
