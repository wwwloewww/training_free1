"""Package the untouched Phase2A 51-test regression into a new Phase2B run.

Mac source/AST/signing only. No model key is read or included. This is an early
regression, not the full 2B-0 gate and never an API authorization receipt.
"""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
from infra.oss import bucket, BUCKET, PREFIX

ROOT=Path(__file__).resolve().parents[3];HERE=Path(__file__).parent;LEGACY=HERE.parent


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-id',required=True);args=ap.parse_args()
    assert re.fullmatch(r'verse-phase2b-rev8-resume-zero-(?:regression|architecture)-[A-Za-z0-9-]+',args.run_id)
    work=ROOT/'work/round2_verse/phase2b_rev8_resume';snapshot=json.loads((work/'historical_snapshot.json').read_text());assert snapshot['objects']>=13191
    if (work/'STOP_LOSS.json').exists():raise PermissionError('Phase2B failed its gate; a new explicit review is required before another run')
    published=ROOT/'results/round2_verse/phase2b_rev8_resume/phase2b_acceptance.json'
    if published.exists() and json.loads(published.read_text()).get('status')=='failed':raise PermissionError('Published Gate2B-0 failure forbids automatic preparation on a fresh checkout')
    folder=work/args.run_id;assert not folder.exists();target=folder/'bundle';target.mkdir(parents=True,mode=0o700)
    for path in LEGACY.glob('*'):
        if path.is_file() and path.suffix=='.py' or path.name in ('config.json','generic_coach.txt','neutral_optimizer_contract.txt','abc.schema.json'):
            shutil.copyfile(path,target/path.name)
    shutil.copytree(HERE,target/'phase2b_rev8_resume',ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    upstream=ROOT/'work/round2_verse/phase2a/upstream'
    assert subprocess.check_output(['git','-C',str(upstream),'rev-parse','HEAD'],text=True).strip()=='d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9'
    for name in ('swe_train_v6.json','swe_val_v6.json','tb_train_v3.json','tb_val_v4.json'):
        dest=target/'upstream/data/splits'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(upstream/'data/splits'/name,dest)
    original={name:hashlib.sha256((upstream/name).read_bytes()).hexdigest() for name in subprocess.check_output(['git','-C',str(upstream),'ls-files'],text=True).splitlines()}
    (target/'original_manifest.json').write_text(json.dumps({'commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9','files':original},indent=2)+'\n')
    subprocess.run([sys.executable,str(LEGACY/'patch_upstream.py'),'--upstream',str(upstream),'--output',str(target/'patched')],check=True)
    old=ROOT/'experiments/round1_hyperagents'
    for source,name in [(old/'nebula_preflight/rootless.py','rootless.py'),(old/'nebula_preflight/userns_exec.py','userns_exec.py'),(old/'containers-stage1a.conf','containers-stage1a.conf'),(old/'Dockerfile.offline','Dockerfile.offline'),(old/'Dockerfile.cpu','Dockerfile.cpu')]:shutil.copyfile(source,target/name)
    for name in ('ledger.py','request_bounds.py','streaming.py'):
        dest=target/'infra/proxy'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'infra/proxy'/name,dest)
    shutil.copyfile(HERE/'engine_ns_runtime.py',target/'engine_ns.py')
    (target/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}})+'\n')
    store=bucket();prefix=PREFIX+'round2_verse/phase2b_rev8_resume/'+args.run_id+'/'
    def sign(method,key,ctype=None):
        assert key.startswith(PREFIX)
        if method=='PUT':assert key.startswith(prefix)
        return store.sign_url(method,key,7*86400,headers={'Content-Type':ctype} if ctype else None)
    storage=json.loads((ROOT/'work/storage_audit/20261210/storage_inventory.json').read_text())
    refs={suffix:next(row for row in storage['existing_objects'] if row['object_key'].endswith(suffix)) for suffix in ('python312-amd64.oci.tar','linux_site.tar.gz')}
    base=refs['python312-amd64.oci.tar'];deps=refs['linux_site.tar.gz'];identity=json.loads((ROOT/'results/round1/stage1a_smoke/cpu_base_identity.json').read_text())
    transfer={'base_get':sign('GET',base['object_key']),'base_sha256':base['sha256'],'config_digest':identity['config_digest'],'dependencies_get':sign('GET',deps['object_key']),'dependencies_sha256':deps['sha256'],'report_put':sign('PUT',prefix+'setup-report.json','application/json')}
    config={'mode':'tests','model_calls_allowed':False,'hard_token_budget':0,'stage1c_authorized':False,'verse_remote_api_authorized':False,'status_put':sign('PUT',prefix+'status.json','application/json'),'results_put':sign('PUT',prefix+'results.tar.gz','application/octet-stream')}
    for name,data in [('private-transfer.json',transfer),('private-offline.json',config)]:
        p=target/name;p.write_text(json.dumps(data));p.chmod(0o600)
    for path in target.rglob('*.py'):ast.parse(path.read_text(),filename=str(path))
    files={str(p.relative_to(target)):hashlib.sha256(p.read_bytes()).hexdigest() for p in target.rglob('*') if p.is_file() and not p.name.startswith('private-')}
    manifest={'baseline_commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'upstream_commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9','files':files,'mode':'tests','model_api_calls_authorized':False,'scope':'untouched Phase2A 51-test regression; Phase2B gate remains pending'}
    (target/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    plan={'run_id':args.run_id,'mode':'tests','bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','source_manifest':manifest,'cpu':12,'gpu':0,'memory_mb':24576,'project':'nebula_trial','queue':'nebula_dev'}
    (folder/'plan.json').write_text(json.dumps(plan,indent=2)+'\n');print(json.dumps({'prepared':True,'run_id':args.run_id,'scope':'legacy51_regression_only','api_credentials_read_or_copied':False,'full_gate_2b0_passed':False}))


if __name__=='__main__':main()
