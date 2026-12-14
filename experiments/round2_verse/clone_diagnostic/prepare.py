"""Mac source/AST/OSS-signing only. Never imports a model or benchmark executor."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import shutil
import subprocess
from infra.oss import BUCKET, PREFIX, bucket

ROOT=Path(__file__).resolve().parents[3]
HERE=Path(__file__).parent
WORK=ROOT/'work/round2_verse/clone_diagnostic'

REAPER='''
                # Diagnostic-only dormant hook: baseline keeps original SIGCHLD
                # behavior until the trusted worker sends SIGUSR1. No actor can
                # signal the root-owned namespace init across UID boundaries.
                reaped = [0]
                busy = [False]
                def reap_children(*_):
                    if busy[0]: return
                    busy[0] = True
                    try:
                        while True:
                            try:
                                dead, _status = os.waitpid(-1, os.WNOHANG)
                            except ChildProcessError:
                                break
                            if dead == 0: break
                            reaped[0] += 1
                        (root/'reaper-count.json').write_text(json.dumps({'reaped':reaped[0]}))
                    finally:
                        busy[0] = False
                def enable_reaping(*_):
                    signal.signal(signal.SIGCHLD, reap_children)
                    reap_children()
                signal.signal(signal.SIGUSR1, enable_reaping)
'''

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-id',required=True);a=ap.parse_args()
    assert a.run_id.startswith('clone-diag-') and all(c.isalnum() or c=='-' for c in a.run_id)
    run=WORK/a.run_id;assert not run.exists();b=run/'bundle';b.mkdir(parents=True,mode=0o700)
    baseline=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
    assert baseline=='2a7260bc345b6767bff417b8e65f24f223eb0986'
    tracked=subprocess.check_output(['git','ls-files','-z']).decode().strip('\0').split('\0')
    (run/'historical_git_sha256.json').write_text(json.dumps({n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in tracked},indent=2)+'\n')
    sources={}
    for source,name in [(HERE/'worker.py','worker.py'),(HERE/'diagnose.py','diagnose.py'),
          (ROOT/'experiments/round2_verse/setup_rootless.py','setup_rootless.py'),
          (ROOT/'experiments/round2_verse/evidence.py','evidence.py'),
          (ROOT/'experiments/round2_verse/phase2b_rev8/runtime.py','rev8_runtime.py'),
          (ROOT/'experiments/round1_hyperagents/containers-stage1a.conf','containers-stage1a.conf'),
          (ROOT/'experiments/round1_hyperagents/Dockerfile.offline','Dockerfile.offline')]:
        shutil.copyfile(source,b/name);sources[name]={'path':str(source.relative_to(ROOT)),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
    original=(ROOT/'experiments/round2_verse/engine_ns.py').read_text()
    anchor='                signal.signal(signal.SIGTERM,lambda *_:os._exit(0))\n'
    assert original.count(anchor)==1
    modified=original.replace(anchor,anchor+REAPER)
    (b/'engine_ns.py').write_text(modified)
    (b/'engine_ns.original.txt').write_text(original)
    sources['engine_ns.py']={'original_path':'experiments/round2_verse/engine_ns.py','original_sha256':hashlib.sha256(original.encode()).hexdigest(),'sole_change':'dormant SIGUSR1 enables SIGCHLD waitpid(WNOHANG), plus initial reap; original baseline signal behavior unchanged'}
    store=bucket();prefix=PREFIX+'round2_verse/clone_diagnostic/'+a.run_id+'/'
    def sign(method,key,ctype=None):
        assert key.startswith(PREFIX)
        if method=='PUT':assert key.startswith(prefix)
        return store.sign_url(method,key,86400,headers={'Content-Type':ctype} if ctype else None)
    storage=json.loads((ROOT/'work/storage_audit/20261210/storage_inventory.json').read_text())
    refs={suffix:next(row for row in storage['existing_objects'] if row['object_key'].endswith(suffix)) for suffix in ('python312-amd64.oci.tar','linux_site.tar.gz')}
    identity=json.loads((ROOT/'results/round1/stage1a_smoke/cpu_base_identity.json').read_text())
    config={'model_calls_allowed':False,'hard_token_budget':0,'scientific_stage_resumption_authorized':False,
            'status_put':sign('PUT',prefix+'status.json','application/json'),'results_put':sign('PUT',prefix+'results.tar.gz','application/octet-stream')}
    transfer={'config_digest':identity['config_digest'],'report_put':sign('PUT',prefix+'unused-setup-report.json','application/json')}
    for name,key,digest in [('base_get','python312-amd64.oci.tar','base_sha256'),('dependencies_get','linux_site.tar.gz','dependencies_sha256')]:
        transfer[name]=sign('GET',refs[key]['object_key']);transfer[digest]=refs[key]['sha256']
    for name,data in [('private-offline.json',config),('private-transfer.json',transfer)]:
        f=b/name;f.write_text(json.dumps(data));f.chmod(0o600)
    (b/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}})+'\n')
    for f in b.rglob('*.py'):ast.parse(f.read_text(),filename=str(f))
    manifest={'baseline_commit':baseline,'diagnostic_scope':'synthetic zero-token container lifecycle, no benchmark records or answers or model credentials','source_origins':sources,'files':{str(f.relative_to(b)):hashlib.sha256(f.read_bytes()).hexdigest() for f in b.rglob('*') if f.is_file() and not f.name.startswith('private-')}}
    (b/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    plan={'run_id':a.run_id,'bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','baseline_commit':baseline,'project':'nebula_trial','queue':'nebula_dev','cpu':12,'gpu':0,'memory_mb':24576,'algo_name':'pytorch260','model_calls_authorized':False,'model_key_read':False,'source_manifest':manifest}
    (run/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    print(json.dumps({'prepared':True,'run_id':a.run_id,'source_files':len(manifest['files']),'model_calls':0}))

if __name__=='__main__':main()
