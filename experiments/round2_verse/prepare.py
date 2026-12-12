"""Mac-safe source packaging and scoped OSS capability construction only.

Never imports VERSE, adapter, worker, model clients or tests. No API credential
is read or copied. Explicit source hashes identify uncommitted offline code.
"""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import shutil
import subprocess
from infra.oss import bucket, BUCKET, PREFIX

ROOT=Path(__file__).resolve().parents[2];SRC=Path(__file__).parent

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-id',required=True);ap.add_argument('--mode',choices=['census','tests','assets','compat'],required=True);ap.add_argument('--compat-scope',choices=['pilot','tb-pilot','swe-pilot','all'],default='pilot')
    ap.add_argument('--compat-domain',choices=['both','swe','tb'],default='both');ap.add_argument('--shards',type=int,default=1);ap.add_argument('--shard',type=int,default=0);ap.add_argument('--case-ids',type=Path);a=ap.parse_args()
    assert 1<=a.shards<=16 and 0<=a.shard<a.shards
    assert a.compat_scope=='all' or (a.compat_domain=='both' and a.shards==1)
    case_ids=None
    if a.case_ids:
        import re
        case_ids=json.loads(a.case_ids.read_text());assert a.mode=='compat' and a.compat_scope=='all' and isinstance(case_ids,list) and case_ids and len(case_ids)==len(set(case_ids)) and all(isinstance(x,str) and re.fullmatch('[0-9a-f]{24}',x) for x in case_ids)
    assert a.run_id.startswith('verse-phase2a-') and a.run_id.replace('-','').isalnum()
    folder=ROOT/'work/round2_verse/phase2a'/a.run_id;assert not folder.exists();target=folder/'bundle';target.mkdir(parents=True,mode=0o700)
    names=['worker.py','census.py','evidence.py'] if a.mode=='census' else [p.name for p in SRC.glob('*.py')]+['config.json','generic_coach.txt','neutral_optimizer_contract.txt','abc.schema.json']
    for name in names:shutil.copyfile(SRC/name,target/name)
    up=ROOT/'work/round2_verse/phase2a/upstream'
    for name in ['swe_train_v6.json','swe_val_v6.json','tb_train_v3.json','tb_val_v4.json']:
        dst=target/'upstream/data/splits'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(up/'data/splits'/name,dst)
    (target/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}})+'\n')
    if a.mode in ('tests','compat'):
        original={name:hashlib.sha256((up/name).read_bytes()).hexdigest() for name in subprocess.check_output(['git','-C',str(up),'ls-files']).decode().splitlines()}
        (target/'original_manifest.json').write_text(json.dumps({'commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9','files':original},indent=2)+'\n')
        subprocess.run([__import__('sys').executable,str(SRC/'patch_upstream.py'),'--upstream',str(up),'--output',str(target/'patched')],check=True)
        old=ROOT/'experiments/round1_hyperagents'
        for source,name in [(old/'nebula_preflight/rootless.py','rootless.py'),(old/'nebula_preflight/userns_exec.py','userns_exec.py'),(old/'containers-stage1a.conf','containers-stage1a.conf'),(old/'Dockerfile.offline','Dockerfile.offline'),(old/'Dockerfile.cpu','Dockerfile.cpu')]:shutil.copyfile(source,target/name)
        for name in ['ledger.py','request_bounds.py','streaming.py']:
            dst=target/'infra/proxy'/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'infra/proxy'/name,dst)
    store=bucket();prefix=PREFIX+'round2_verse/phase2a/'+a.run_id+'/'
    def sign(method,key,content_type=None):
        if method=='PUT':assert key.startswith(prefix)
        assert key.startswith(PREFIX)
        return store.sign_url(method,key,7*86400,headers={'Content-Type':content_type} if content_type else None)
    config={'mode':a.mode,'model_calls_allowed':False,'hard_token_budget':0,'stage1c_authorized':False,'verse_remote_api_authorized':False,
            'status_put':sign('PUT',prefix+'status.json','application/json'),'results_put':sign('PUT',prefix+'results.tar.gz','application/octet-stream')}
    if a.mode=='assets':
        original=ROOT/'work/round2_verse/phase2a/verse-phase2a-census-20261211-v1'
        source=json.loads((original/'plan.json').read_text());receipt=json.loads((original/'cli_verified_receipt.json').read_text())
        assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
        config.update(census_input_get=sign('GET',source['results_key']),census_input_sha256=receipt['sha256'])
        cached_reader=ROOT/'work/round2_verse/phase2a/dependency-assets/duckdb.json'
        if cached_reader.exists():
            dependency=json.loads(cached_reader.read_text())
            assert dependency['official_pypi_digest_matches'] and dependency['oss_cli_full_readback_verified'] and dependency['local_binary_copies_deleted']
            config['duckdb_wheel']={'get':sign('GET',dependency['key']),'filename':dependency['filename'],'sha256':dependency['sha256'],'bytes':dependency['bytes']}

    if a.mode=='compat':
        original=ROOT/'work/round2_verse/phase2a/verse-phase2a-assets-20261211-v3'
        source=json.loads((original/'plan.json').read_text());receipt=json.loads((original/'cli_verified_receipt.json').read_text())
        assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified']
        config.update(assets_input_get=sign('GET',source['results_key']),assets_input_sha256=receipt['sha256'],compat_scope=a.compat_scope,compat_domain=a.compat_domain,compat_shards=a.shards,compat_shard=a.shard)
        if case_ids is not None:config['compat_case_ids']=sorted(case_ids)
        caps={}
        for domain,role,name in [('swe','train','swe_train_v6.json'),('swe','val','swe_val_v6.json'),('tb','train','tb_train_v3.json'),('tb','val','tb_val_v4.json')]:
            for iid in json.loads((up/'data/splits'/name).read_text())['instance_ids']:
                case_id=hashlib.sha256((domain+'/'+role+'/'+iid).encode()).hexdigest()[:24]
                image_key=prefix+'images/'+case_id+'/image.archive.tar';ack_key=prefix+'images/'+case_id+'/cli-verified.json'
                case_key=prefix+'cases/'+case_id+'/evidence.tar.gz'
                caps[case_id]={'image_put':sign('PUT',image_key,'application/octet-stream'),'receipt_get':sign('GET',ack_key),'image_suffix':image_key.removeprefix(PREFIX),'receipt_suffix':ack_key.removeprefix(PREFIX),'case_put':sign('PUT',case_key,'application/octet-stream'),'case_suffix':case_key.removeprefix(PREFIX)}
        config['image_capabilities']=caps
        config['case_index_put']=sign('PUT',prefix+'case-index.json','application/json')
        # Deterministic exact read capabilities for not-yet-acquired public SWE
        # images. Receipts contain hashes/IDs only, never signed URLs.
        index_path=ROOT/'work/round2_verse/phase2a/verse-phase2a-compat-20261211-v1/verified_metadata/compatibility_matrix.json'
        index=json.loads(index_path.read_text())['rows'];public_inputs={}
        for row in index:
            if row['domain']!='swe' or not row.get('image_reference'):continue
            ref=row['image_reference'];ref=ref if ref.startswith('docker.io/') else 'docker.io/'+ref
            name=hashlib.sha256(ref.encode()).hexdigest();base=PREFIX+'round2_verse/phase2a/source-images-20261211/'+name+'/'
            public_inputs[row['case_id']]={'reference':ref,'image_get':sign('GET',base+'image.oci.tar'),'receipt_get':sign('GET',base+'verified.json'),'image_suffix':(base+'image.oci.tar').removeprefix(PREFIX),'receipt_suffix':(base+'verified.json').removeprefix(PREFIX)}
        config['public_input_capabilities']=public_inputs

        cached_images={}
        image_receipts=[*(ROOT/'work/round2_verse/phase2a/public-image-cache').glob('*/producer_receipt.json'),*(ROOT/'work/round2_verse/phase2a/public-input-cache').glob('*/producer_receipt.json')]
        for identity_path in image_receipts:
            verified=identity_path.with_name('cli_verified_receipt.json')
            if not verified.exists():continue
            image=json.loads(identity_path.read_text());receipt=json.loads(verified.read_text())
            assert receipt['outer_sha256']==image['sha256'] and receipt['oss_cli_full_readback_verified'] and receipt['all_oci_blob_sha256_verified'] and image['image_id'] in receipt['image_config_ids']
            cached_images[image['reference']]={'get':sign('GET',image['key']),'sha256':image['sha256'],'bytes':image['bytes'],'image_id':image['image_id'],'manifest_digest':image['manifest_digest'],'object_suffix':image['key'].removeprefix(PREFIX),'archive_format':receipt.get('archive_format','oci-archive'),'cli_verified':True}
        config['public_task_image_cache']=cached_images
        task_environments={}
        for previous in sorted((ROOT/'work/round2_verse/phase2a').glob('verse-phase2a-*')):
            for result_path in sorted((previous/'verified_metadata/cases').glob('*/qualification.json')):
                result=json.loads(result_path.read_text());case_id=result['case_id'];recipe=result_path.with_name('grader_cache_recipe.json');verified=previous/('image-cli-'+case_id+'.json')
                if result.get('domain')!='tb' or case_id in task_environments or not recipe.exists() or not verified.exists():continue
                cache=result.get('image_cache');receipt=json.loads(verified.read_text());spec=json.loads(recipe.read_text())
                if not cache or not receipt.get('oss_cli_full_readback_verified') or not receipt.get('all_oci_blob_sha256_verified') or receipt['outer_sha256']!=cache['sha256'] or cache['image_id'] not in receipt['image_config_ids']:continue
                task_environments[case_id]={'get':sign('GET',PREFIX+cache['object_suffix']),'sha256':cache['sha256'],'bytes':cache['bytes'],'image_id':cache['image_id'],'source_sha256':result['source_sha256'],'official_test_runner_sha256':spec['original_test_runner_sha256'],'recipe_sha256':spec.get('recipe_sha256'),'cli_verified':True,'origin_run':previous.name,'object_suffix':cache['object_suffix'],'archive_format':receipt.get('archive_format','oci-archive'),'status':'environment_OCI_verified_only_not_task_qualification'}
        recovered_index=ROOT/'work/round2_verse/phase2a/recovered_environment_cache.json'
        if recovered_index.exists():
            recovered=json.loads(recovered_index.read_text())
            assert recovered['baseline']=='e7a1f8872f08aedd48e7584c666f1e04051fa947' and recovered['qualification_results_recovered'] is False
            for case_id,item in recovered['environments'].items():
                assert case_id==item['case_id'] and item['cli_verified'] and item['object_suffix'].startswith('round2_verse/phase2a/')
                proof=json.loads((ROOT/'work/round2_verse/phase2a'/item['origin_run']/('image-cli-'+case_id+'.json')).read_text())
                assert proof['oss_cli_full_readback_verified'] and proof['all_oci_blob_sha256_verified'] and proof['outer_sha256']==item['sha256'] and item['image_id'] in proof['image_config_ids']
                task_environments.setdefault(case_id,{**item,'get':sign('GET',PREFIX+item['object_suffix'])})
        config['trusted_task_environment_cache']=task_environments


    if a.mode in ('tests','compat'):
        index=json.loads((ROOT/'work/storage_audit/20261210/storage_inventory.json').read_text())
        refs={suffix:next(x for x in index['existing_objects'] if x['object_key'].endswith(suffix)) for suffix in ['python312-amd64.oci.tar','linux_site.tar.gz']}
        base=refs['python312-amd64.oci.tar'];deps=refs['linux_site.tar.gz']
        identity=json.loads((ROOT/'results/round1/stage1a_smoke/cpu_base_identity.json').read_text())
        transfer={'base_get':sign('GET',base['object_key']),'base_sha256':base['sha256'],'config_digest':identity['config_digest'],'dependencies_get':sign('GET',deps['object_key']),'dependencies_sha256':deps['sha256'],'report_put':sign('PUT',prefix+'setup-report.json','application/json')}
        private_transfer=target/'private-transfer.json';private_transfer.write_text(json.dumps(transfer));private_transfer.chmod(0o600)
    private=target/'private-offline.json';private.write_text(json.dumps(config));private.chmod(0o600)
    files={str(p.relative_to(target)):hashlib.sha256(p.read_bytes()).hexdigest() for p in target.rglob('*') if p.is_file() and not p.name.startswith('private-')}
    for p in target.rglob('*.py'):ast.parse(p.read_text(),filename=str(p))
    manifest={'baseline_commit':subprocess.check_output(['git','rev-parse','HEAD']).decode().strip(),'upstream_commit':'d8ff0adab0cf82e13d7878f84ff84f823cb2f6c9','files':files,'mode':a.mode,'model_api_calls_authorized':False}
    if a.mode=='compat':manifest['compatibility_selection']={'scope':a.compat_scope,'domain':a.compat_domain,'shards':a.shards,'shard':a.shard,'case_ids':case_ids}
    (target/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    plan={'run_id':a.run_id,'mode':a.mode,'bucket':BUCKET,'prefix':prefix,'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','case_index_key':prefix+'case-index.json','source_manifest':manifest,'cpu':12,'gpu':0,'memory_mb':24576,'project':'nebula_trial','queue':'nebula_dev'}
    (folder/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    print(json.dumps({'prepared':True,'mode':a.mode,'run_id':a.run_id,'source_files':len(files),'api_credentials_copied':False}))

if __name__=='__main__':main()
