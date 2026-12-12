"""Mac-only source/signing preparation for delivery history storage audit."""
from pathlib import Path
import argparse
import ast
import hashlib
import json
import re
from infra.oss import bucket,BUCKET,PREFIX


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-id',required=True);args=parser.parse_args()
    if not re.fullmatch(r'verse-phase2b-storage-history-[A-Za-z0-9-]+',args.run_id):raise ValueError('Storage-only run name')
    root=Path(__file__).resolve().parents[3];work=root/'work/round2_verse/phase2b';stop=json.loads((work/'STOP_LOSS.json').read_text())
    if stop['new_experiment_or_test_run_authorized'] is not False or 'history_readonly_SHA_audit' not in stop['allowed_remaining_actions']:
        raise PermissionError('Only remaining delivery storage audit is allowed')
    tool=json.loads((work/'ossutil_linux_cache_receipt.json').read_text())
    if tool['whole_OSS_CLI_SHA_verified'] is not True or tool['executed_on_Mac'] is not False:raise PermissionError('Pinned Linux CLI cache required')
    old=json.loads((work/'historical_archive_plan.json').read_text());done={json.loads(line)['key'] for line in (work/'historical_archive_cli_receipts.jsonl').read_text().splitlines()}
    selected=[row for row in old['objects'] if row['key'] not in done]
    if not selected:raise ValueError('Nothing remains to audit')
    run=work/args.run_id;bundle=run/'bundle';bundle.mkdir(parents=True,exist_ok=False)
    source=Path(__file__).with_name('history_storage_worker.py').read_bytes();ast.parse(source);(bundle/'worker.py').write_bytes(source)
    (bundle/'evidence.py').write_bytes((root/'experiments/round2_verse/evidence.py').read_bytes())
    plan={'schema':'phase2b-delivery-storage-plan/v1','mode':'history_readonly_delivery','objects':selected,
          'historical_expected_SHAs_unchanged':True,'scientific_tests_allowed':False,'models_allowed':False}
    (bundle/'history-read-plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    store=bucket();prefix=PREFIX+'round2_verse/phase2b/'+args.run_id+'/'
    def sign(method,key,content_type=None):
        if method=='PUT' and not key.startswith(prefix):raise PermissionError('New delivery prefix only')
        if method=='GET' and key not in {row['key'] for row in selected}|{tool['object_key']}:raise PermissionError('Exact immutable source GET only')
        return store.sign_url(method,key,7*86400,headers={'Content-Type':content_type} if content_type else None)
    private={'mode':'history_readonly_delivery','hard_token_budget':0,'model_calls_allowed':False,
             'tool_get':sign('GET',tool['object_key']),'tool_sha256':tool['sha256'],'tool_bytes':tool['bytes'],
             'object_get':{row['key']:sign('GET',row['key']) for row in selected},
             'status_put':sign('PUT',prefix+'status.json','application/json'),
             'results_put':sign('PUT',prefix+'results.tar.gz','application/octet-stream')}
    file=bundle/'private-storage.json';file.write_text(json.dumps(private));file.chmod(0o600)
    (bundle/'cluster.json').write_text(json.dumps({'worker':{'cpu':1200,'gpu':0,'memory':24576}})+'\n')
    manifest={'scope':'delivery-only history OSS CLI reads and SHA; zero experiments','files':{
       name:hashlib.sha256((bundle/name).read_bytes()).hexdigest() for name in ('worker.py','evidence.py','history-read-plan.json','cluster.json')},
       'baseline_commit':'d8551e91946ae6cd19aa1c4d9bdb0e85c6bc3a2c','model_api_calls_authorized':False}
    (bundle/'source-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    outer={'run_id':args.run_id,'mode':'history_readonly_delivery','bucket':BUCKET,'prefix':prefix,
       'status_key':prefix+'status.json','results_key':prefix+'results.tar.gz','source_manifest':manifest,
       'cpu':12,'gpu':0,'memory_mb':24576,'project':'nebula_trial','queue':'nebula_dev','object_count':len(selected),
       'read_bytes':sum(row['bytes'] for row in selected),'new_experiment_or_test_run':False}
    (run/'plan.json').write_text(json.dumps(outer,indent=2)+'\n');print(json.dumps({k:outer[k] for k in ('run_id','mode','object_count','read_bytes','new_experiment_or_test_run')}))


if __name__=='__main__':main()
