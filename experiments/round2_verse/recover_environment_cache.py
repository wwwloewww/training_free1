"""Recover only independently CLI-verified image identities from failed workers.

Status requests identify the exact output object. The pinned source Git blob
binds the unchanged official runner. This recovers no task verdict or lost log:
all three controls must run again in the replacement CPU worker.
"""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'work/round2_verse/phase2a'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);args=ap.parse_args();r=args.run_dir
    platform=json.loads((r/'platform-check.json').read_text())
    assert platform['platform_status']=='FAILED'
    plan=json.loads((r/'plan.json').read_text());baseline=plan['source_manifest']['baseline_commit']
    assert baseline=='e7a1f8872f08aedd48e7584c666f1e04051fa947'
    rows={x['case_id']:x for x in json.loads((WORK/'verse-phase2a-compat-20261211-v1/verified_metadata/compatibility_matrix.json').read_text())['rows']}
    sources={x['name']:x for x in json.loads((WORK/'verse-phase2a-assets-20261211-v3/verified_metadata/census/public_task_sources.json').read_text())}
    requests={}
    for line in (r/'status-pump.log').read_text().splitlines():
        try:item=json.loads(line)
        except ValueError:continue
        request=item.get('compat_progress',{}).get('image_verify_request')
        if request:
            key=request['case_id']
            assert key not in requests or requests[key]==request
            requests[key]=request
    output=WORK/'recovered_environment_cache.json'
    result=json.loads(output.read_text()) if output.exists() else {'baseline':baseline,'qualification_results_recovered':False,'environments':{}}
    for proof_path in sorted(r.glob('image-cli-*.json')):
        key=proof_path.stem.removeprefix('image-cli-');row=rows[key];request=requests[key];proof=json.loads(proof_path.read_text())
        assert row['domain']=='tb' and proof['outer_sha256']==request['sha256'] and proof['bytes']==request['bytes']
        assert proof['oss_cli_full_readback_verified'] and proof['all_oci_blob_sha256_verified'] and request['image_id'] in proof['image_config_ids']
        assert request['object_suffix'].startswith('round2_verse/phase2a/'+r.name+'/images/'+key+'/')
        source=sources[row['source']];repo=WORK/'public-git-metadata'/row['source']
        # Read source bytes for SHA only. Never checkout, import or execute them.
        base=('original-tasks/' if row['source']=='tb1' else '')+row['instance_id']+'/'
        paths=subprocess.check_output(['git','-C',str(repo),'ls-tree','-r','--name-only',source['commit'],'--',base],timeout=60).decode().splitlines()
        runner=next((base+p for p in ('run-tests.sh','tests/test.sh') if base+p in paths),None);assert runner
        blob=subprocess.check_output(['git','-c','credential.helper=','-C',str(repo),'show',source['commit']+':'+runner],stderr=subprocess.PIPE,timeout=180)
        item={**{k:request[k] for k in ('case_id','sha256','bytes','image_id','object_suffix','archive_format')},'source_sha256':row['source_sha256'],'official_test_runner_sha256':hashlib.sha256(blob).hexdigest(),'official_runner_git_commit':source['commit'],'official_runner_git_path':runner,'recipe_sha256':None,'recipe_unavailable_from_failed_archive':True,'cli_verified':True,'origin_run':r.name,'origin_source_manifest_sha256':hashlib.sha256(json.dumps(plan['source_manifest'],sort_keys=True,separators=(',',':')).encode()).hexdigest(),'status':'environment_OCI_verified_only_not_task_qualification'}
        assert key not in result['environments'] or result['environments'][key]==item
        result['environments'][key]=item
    output.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'verified_environment_images_recovered':len(result['environments']),'qualification_results_recovered':False,'model_api_calls':0,'api_tokens':0}))


if __name__=='__main__':main()
