"""Prepare a CPU-only Stage1A calibration bundle; never includes test data."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from infra.oss import BUCKET, PREFIX, sign

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT/'experiments/round1_hyperagents'
SHA = '59a68f672dfb92c74aeb7e61535d776fb36e172d'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run-id',required=True)
    p.add_argument('--slots',type=int,default=1024)
    args = p.parse_args()
    if not args.run_id.replace('-','').isalnum() or not 1<=args.slots<=2048:
        raise ValueError('Invalid bounded run configuration')
    subprocess.run([sys.executable,'-m','experiments.round1_hyperagents.prepare_rootless_bundle',
                    '--run-id',args.run_id],check=True,cwd=ROOT)
    target = ROOT/'work/baseline_bundles'/args.run_id
    target.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(ROOT/'work/rootless_bundle',target)
    target.chmod(0o700)
    for name in ('baseline_worker.py','micro_only_worker.py','rpc_gateway.py','solver_runner.py','sdk_transport.py'):
        shutil.copyfile(SOURCE/name,target/name)
    shutil.copytree(ROOT/'work/s0_pristine',target/'s0')
    shutil.copyfile(ROOT/'results/round1/stage1a_smoke/s0_source_manifest.json',target/'s0-manifest.json')
    for path in ('domains/report.py','domains/paper_review/utils.py','domains/imo/grading_utils.py'):
        data = subprocess.check_output(['git','-C',str(ROOT/'external/HyperAgents'),'show',SHA+':'+path])
        dest = target/'evaluator'/path
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(data)
    splits = json.loads((ROOT/'results/round1/stage1a_smoke/split_manifest.json').read_text())
    for domain,names in (('paper_review',('source_train','source_val')),('imo_grading',('train','val'))):
        for name in names:
            data = (ROOT/'work/evolution_data'/domain/(name+'.csv')).read_bytes()
            assert hashlib.sha256(data).hexdigest()==splits['domains'][domain]['splits'][name]['sha256']
            dest = target/'data'/domain/(name+'.csv')
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
    assert not list((target/'data').rglob('*test*'))
    aliases = {'solver_qwen':'qwen3.6-plus-2026-04-02','solver_cross':'glm-5','coach_qwen':'qwen4-max'}
    prefix = PREFIX+'stage1a/'+args.run_id+'/rpc/'
    status_key = prefix+'status.json'
    result_key = prefix+'results.tar.gz'
    progress_key = prefix+'progress.json'
    control_key = prefix+'control.json'
    slots = [{'put':sign('PUT',prefix+f'requests/{i:05d}.json','application/json'),
              'get':sign('GET',prefix+f'responses/{i:05d}.json')} for i in range(args.slots)]
    private = {'run_id':args.run_id,'aliases':aliases,'slots':slots,
               'status_put':sign('PUT',status_key,'application/json'),
               'results_put':sign('PUT',result_key,'application/octet-stream'),
               'progress_put':sign('PUT',progress_key,'application/json'),
               'control_get':sign('GET',control_key)}
    secret = target/'private-rpc.json'
    secret.write_text(json.dumps(private))
    secret.chmod(0o600)
    public_manifest = {'run_id':args.run_id,'upstream_commit':SHA,'files':{}}
    for path in sorted(target.rglob('*')):
        if path.is_file() and not path.name.startswith('private-') and path.name!='source-manifest.json':
            public_manifest['files'][str(path.relative_to(target))] = hashlib.sha256(path.read_bytes()).hexdigest()
    (target/'source-manifest.json').write_text(json.dumps(public_manifest,indent=2))
    plan_dir = ROOT/'work/baseline_plans'/args.run_id
    plan_dir.mkdir(parents=True,exist_ok=False)
    plan = {'run_id':args.run_id,'bundle':str(target),'aliases':aliases,'slot_count':args.slots,
            'rpc_prefix':prefix,'status_key':status_key,'results_key':result_key,
            'progress_key':progress_key,'control_key':control_key,
            'status_object':'oss://'+BUCKET+'/'+status_key,'results_object':'oss://'+BUCKET+'/'+result_key,
            'progress_object':'oss://'+BUCKET+'/'+progress_key,
            'stage':'1A','gpu':0,'stage1b_authorized':False}
    (plan_dir/'plan.json').write_text(json.dumps(plan,indent=2))
    print(json.dumps({'status':'prepared_not_submitted','bundle':str(target),'plan':str(plan_dir/'plan.json'),
                      'slots':args.slots,'contains_test_data':False,'contains_long_lived_credentials':False}))


if __name__ == '__main__':
    main()
