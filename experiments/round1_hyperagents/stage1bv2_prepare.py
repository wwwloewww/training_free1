"""Package a fresh approved Nebula-only V2 run; never execute any actor or API.

Read original prepared inputs from their already SHA-verified OSS archive. Only
bounded per-object transfer capabilities and a host-only API credential enter
private deployment files; none enter Git or scientific archives.
"""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from infra.oss import bucket,BUCKET,PREFIX

ROOT=Path(__file__).resolve().parents[2];SOURCE=ROOT/'experiments/round1_hyperagents'
sha=lambda b:hashlib.sha256(b).hexdigest()


def main():
    p=argparse.ArgumentParser();p.add_argument('--run-id',required=True);p.add_argument('--api-config',type=Path,required=True)
    args=p.parse_args();assert args.run_id.startswith('stage1bv2-') and args.run_id.replace('-','').isalnum()
    run=ROOT/'work/stage1b_v2/approved';target=run/'bundle';assert not target.exists(),'Never overwrite a submitted or uncertain run'
    target.mkdir(mode=0o700)
    original_prefix='work/stage1b/stage1b-s2-eval-resume-20261209-v1/bundle/'
    original_archive=run/'prepared_inputs.tar.gz'
    index=json.loads((ROOT/'work/storage_audit/20261210/storage_inventory.json').read_text())
    original_record=next(r for r in index['supplements'] if r['group']=='prepared_inputs');assert sha(original_archive.read_bytes())==original_record['sha256']
    with tarfile.open(original_archive) as archive:
        original_manifest=json.load(archive.extractfile(original_prefix+'source-manifest.json'))
        transfer=json.load(archive.extractfile(original_prefix+'private-transfer.json'))
        for member in archive:
            if not member.isfile() or not member.name.startswith(original_prefix):continue
            rel=member.name[len(original_prefix):]
            if rel.startswith('private-') or rel=='source-manifest.json' or any(part.startswith('.') for part in Path(rel).parts):continue
            assert '..' not in Path(rel).parts
            data=archive.extractfile(member).read()
            if rel in original_manifest['files']:assert sha(data)==original_manifest['files'][rel]
            destination=target/rel;destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(data)
    # Replace only approved coach contract and mount plumbing. All historical files remain read-only originals.
    for path in SOURCE.glob('stage1bv2_*.py'):shutil.copyfile(path,target/'runtime'/path.name)
    helper=(SOURCE/'step2a_proposals.py').read_text().replace('from .edit_policy import','from edit_policy import')
    (target/'runtime/step2a_proposals.py').write_text(helper)
    original_runtime=(SOURCE/'stage1b_runtime.py').read_text()
    fragment="        argv+=['-v',str(self.root/'runtime/sandbox_limits.py')+':/sandbox_limits.py:ro']\n        argv+=['trainingfree1-stage1a-cpu','python','/sandbox_limits.py']+command"
    replacement="        if any(dest=='/runner' for src,dest,mode in mounts):\n            launcher='/runner/sandbox_limits.py'\n        else:\n            argv+=['-v',str(self.root/'runtime/sandbox_limits.py')+':/sandbox_limits.py:ro']\n            launcher='/sandbox_limits.py'\n        argv+=['trainingfree1-stage1a-cpu','python',launcher]+command"
    assert original_runtime.count(fragment)==1
    (target/'runtime/stage1b_runtime.py').write_text(original_runtime.replace(fragment,replacement))
    runner=(SOURCE/'stage1b_coach_runner.py').read_text();assert runner.count("'max_tool_calls':40")==1 and runner.count('protect(modules,counts,40)')==1
    runner=runner.replace("'max_tool_calls':40","'max_tool_calls':80").replace('protect(modules,counts,40)','protect(modules,counts,80)')
    runner=runner.replace('        from meta_agent import MetaAgent','        from stage1bv2_actor_contract import install\n        install()\n        from meta_agent import MetaAgent')
    (target/'actor_runtime/stage1b_coach_runner.py').write_text(runner)
    for name in ['stage1bv2_actor_contract.py','stage1bv2_gate_actor.py','sandbox_limits.py']:
        shutil.copyfile(SOURCE/name,target/'actor_runtime'/name)
    prompt=(ROOT/'results/round1/step2a_preflight/I0_aware_prompt.txt').read_text()
    official=(SOURCE/'proposals/step2a/official_meta_agent.py.txt').read_text()
    literal='        instruction = f'+repr(prompt)
    old='        instruction = f"Modify any part of the codebase at `{repo_path}`."'
    assert official.count(old)==1;aware=official.replace(old,literal)
    (target/'official_meta_agent.py').write_text(aware)
    (target/'approved_prompt.txt').write_text(prompt)
    identity=json.loads((ROOT/'results/round1/step2a_preflight/frozen_seed_identity.json').read_text())
    for name,h in identity['solver_files_sha256'].items():assert sha((target/'s0'/name).read_bytes())==h
    for split in ('source_train','source_val'):assert sha((target/'data/paper_review'/(split+'.csv')).read_bytes())==identity['source_files'][split]['sha256']
    assert json.loads((target/'s0-manifest.json').read_text())['source_collection_sha256']==identity['s0_source_collection_sha256']
    (target/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}}))
    # Freeze the original proxy/rate/budget implementation, with no Mac coordinator.
    for path in (ROOT/'infra/proxy').glob('*.py'):
        dst=target/'infra/proxy'/path.name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,dst)
    for name in ['stage1b_rpc.py','stage1b_runtime.py','firewall.py','edit_policy.py','tool_limits.py','test_step2a.py','step2a_proposals.py','test_stage1bv2_contract.py']:
        dst=target/'experiments/round1_hyperagents'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(SOURCE/name,dst)
    shutil.copytree(SOURCE/'proposals/step2a',target/'experiments/round1_hyperagents/proposals/step2a')
    dst=target/'results/round1/step2a_preflight';dst.mkdir(parents=True)
    shutil.copyfile(ROOT/'results/round1/step2a_preflight/frozen_seed_identity.json',dst/'frozen_seed_identity.json')
    shutil.copyfile(SOURCE/'stage1bv2_worker.py',target/'stage1bv2_worker.py')
    # Every executable source is parsed, never imported on the Mac.
    for path in target.rglob('*.py'):ast.parse(path.read_text(),filename=str(path))
    rate_records=json.loads((run/'frozen_rate_policy.json').read_text());frozen=rate_records['work/stage1b/stage1b-s2-eval-resume-20261209-v1/plan.json']
    policy={model:{'enable_thinking':True,'temperature':0,'stream_wall_seconds':3600,'reservation_tokens':300000,'reservation_mode':'qwen_text_wire_upper',
        'description':'Stage1B fixed thinking=true and temperature=0',
        'reservation_basis':'300k floor; JSON text wire bytes plus 4096+1024/message framing, model-native reasoning allowance and requested answer cap; long inputs increase reservation, bounded by native context/output limits; never an estimate of settled usage'}
        for model in ('qwen4-max','qwen3.6-plus-2026-04-02')}
    prefix=PREFIX+'stage1bv2/'+args.run_id+'/'
    store=bucket()
    def sign(method,key,kind=None):
        assert key.startswith(PREFIX) and '..' not in Path(key).parts
        if method=='PUT':assert key.startswith(prefix)
        return store.sign_url(method,key,7*86400,headers={'Content-Type':kind} if kind else None)
    status=prefix+'status.json';progress=prefix+'progress.json';result=prefix+'main-results.tar.gz'
    seeds={name:{'name':name,'seed':seed,'run_id':args.run_id+'-'+name,'actor_uid':10000+i,'question_concurrency':16,
        'hard_token_budget':80000000,'aliases':{'coach_qwen':'qwen4-max','solver_qwen':'qwen3.6-plus-2026-04-02'},'model_policy':policy}
        for i,(name,seed) in enumerate(zip(('s1','s2','s3'),(42,43,44)),1)}
    config={'stage':'1B','phase':'1B-v2','run_id':args.run_id,'remote_run_authorized':True,'model_calls_allowed':True,
        'stage1c_authorized':False,'verse_remote_api_authorized':False,'same_role_model_prefix_compatibility':True,
        'legacy_model_prefix_compatibility':False,'seeds':seeds,'rate_limits':frozen['rate_limits'],
        'serialize_oversized_traffic_bounds':frozen.get('serialize_oversized_traffic_bounds',False),
        'status_put':sign('PUT',status,'application/json'),'progress_put':sign('PUT',progress,'application/json'),
        'results_put':sign('PUT',result,'application/octet-stream'),
        'seed_results_put':{n:sign('PUT',prefix+n+'/results.tar.gz','application/octet-stream') for n in seeds},
        'checkpoint_put':{n:[sign('PUT',prefix+n+f'/checkpoints/gen{g:02d}.tar.gz','application/octet-stream') for g in range(16)] for n in seeds},
        'checkpoint_ack_get':{n:[sign('GET',prefix+n+f'/verified/gen{g:02d}.json') for g in range(16)] for n in seeds},
        'coordinator_snapshots':[{'put':sign('PUT',prefix+f'coordinator/snapshot{i:04d}.tar.gz','application/octet-stream')} for i in range(4096)]}
    api_config=json.loads(args.api_config.read_text());locator=api_config['credential']
    secret=subprocess.run(['/usr/bin/security','find-generic-password','-s',locator['service'],'-a',locator['account'],'-w'],capture_output=True,text=True,timeout=20)
    assert secret.returncode==0 and secret.stdout.strip(),'Existing project credential is not available'
    config['api_material']={'base_url':api_config['base_url'].rstrip('/'),'key':secret.stdout.strip()}
    private=target/'private-stage1b.json';private.write_text(json.dumps(config));private.chmod(0o600)
    def asset_key(digest,suffix):
        # Storage audit deliberately removed all expired signed capabilities.
        # Resolve the immutable asset by its preserved digest, never by a URL.
        rows=[r for r in index['existing_objects'] if r['sha256']==digest and r['object_key'].endswith(suffix)]
        assert len(rows)==1
        return rows[0]['object_key']
    original_transfer={
        'base_get':sign('GET',asset_key(transfer['base_sha256'],'python312-amd64.oci.tar')),'base_sha256':transfer['base_sha256'],
        'config_digest':transfer['config_digest'],'dependencies_get':sign('GET',asset_key(transfer['dependencies_sha256'],'linux_site.tar.gz')),
        'dependencies_sha256':transfer['dependencies_sha256'],'report_put':sign('PUT',prefix+'cpu_setup_report.json','application/json')}
    private=target/'private-transfer.json';private.write_text(json.dumps(original_transfer));private.chmod(0o600)
    commit=subprocess.check_output(['git','rev-parse','HEAD'],text=True,cwd=ROOT).strip()
    manifest={'stage':'1B-v2','runtime_commit':commit,'baseline_commit':'f9ecb62047f7ec239e6d366271c3b0994afbca9b',
        'upstream_commit':original_manifest['upstream_commit'],'seed_sha256':identity['s0_source_collection_sha256'],
        'split_manifest_sha256':identity['split_manifest_sha256'],'approved_prompt_template_sha256':sha(prompt.encode()),
        'initial_meta_sha256':sha(aware.encode()),'upstream_official_meta_sha256':sha(official.encode()),
        'prompt_terminal_newline_preserved_exactly':True,
        'files':{p.relative_to(target).as_posix():sha(p.read_bytes()) for p in sorted(target.rglob('*')) if p.is_file() and not p.name.startswith('private-') and p.name!='source-manifest.json'}}
    (target/'source-manifest.json').write_text(json.dumps(manifest,indent=2))
    plan={'stage':'1B-v2','run_id':args.run_id,'runtime_commit':commit,'bundle':str(target),'bucket':BUCKET,'prefix':prefix,
        'status_key':status,'progress_key':progress,'results_key':result,'seeds':seeds,
        'seed_results_keys':{n:prefix+n+'/results.tar.gz' for n in seeds},
        'checkpoint_keys':{n:[prefix+n+f'/checkpoints/gen{g:02d}.tar.gz' for g in range(16)] for n in seeds},
        'checkpoint_ack_keys':{n:[prefix+n+f'/verified/gen{g:02d}.json' for g in range(16)] for n in seeds},
        'coordinator_snapshot_keys':[prefix+f'coordinator/snapshot{i:04d}.tar.gz' for i in range(4096)],
        'resource_profile':{'cpu':12,'gpu':0,'memory_mb':24576},'rate_policy_source':'stage1b-s2-eval-resume-20261209-v1',
        'remote_run_authorized':True,'model_calls_allowed':True,'stage1c_authorized':False,'verse_remote_api_authorized':False,
        'historical_inputs_read_only':True,'model_calls_on_mac':0}
    (run/'plan.json').write_text(json.dumps(plan,indent=2));(run/'plan.json').chmod(0o600)
    print(json.dumps({'status':'prepared_not_submitted','run_id':args.run_id,'files':len(manifest['files']),'seed_sha256':manifest['seed_sha256'],'prompt_sha256':manifest['approved_prompt_template_sha256'],'secrets_printed':False}))

if __name__=='__main__':main()
