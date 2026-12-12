"""Freeze score-independent recovery IDs from source failure/timing evidence.

Original worker archives must still confirm source-only failure and no official
grader result before aggregation accepts a recovery. No benchmark code runs here.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import time

ROOT=Path(__file__).resolve().parents[2];WORK=ROOT/'work/round2_verse/phase2a'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--selection-id',required=True);ap.add_argument('--min-cases',type=int,default=4);ap.add_argument('--max-cases',type=int,default=16);args=ap.parse_args()
    assert re.fullmatch('[0-9]{8}-b[0-9]+',args.selection_id) and 1<=args.min_cases<=args.max_cases<=160
    ids=[]
    for role,name in [('train','swe_train_v6.json'),('val','swe_val_v6.json')]:
        ids.extend(hashlib.sha256(('swe/'+role+'/'+iid).encode()).hexdigest()[:24] for iid in json.loads((WORK/'upstream/data/splits'/name).read_text())['instance_ids'])
    reserved=set()
    for r in WORK.glob('verse-phase2a-source-recovery-*'):
        if (r/'plan.json').exists():reserved.update(json.loads((r/'plan.json').read_text())['source_manifest']['compatibility_selection']['case_ids'])
    found=[]
    for shard in range(4):
        r=WORK/f'verse-phase2a-full-swe-s{shard}-20261211-v1';private=json.loads((r/'bundle/private-offline.json').read_text())
        assert private['model_calls_allowed'] is False and private['hard_token_budget']==0
        positions={key:i for i,key in enumerate(key for key in ids if int(key,16)%4==shard)};events=[];archived_rows=None;archive_proof=None
        if (r/'cli_verified_receipt.json').exists():
            archive_proof=json.loads((r/'cli_verified_receipt.json').read_text());status=json.loads((r/'latest-status.json').read_text())
            assert archive_proof['oss_cli_full_readback_verified'] and archive_proof['all_member_sha256_verified'] and archive_proof['readback_deleted']
            assert status.get('terminal') and status['exit_code']==0 and status['model_api_calls']==status['api_tokens']==0
            matrix=json.loads((r/'verified_metadata/compatibility_matrix.json').read_text())
            assert matrix['scope']=='all' and matrix['partition']=={'domain':'swe','shard':shard,'shards':4}
            archived_rows={row['case_id']:row for row in matrix['rows']};assert len(archived_rows)==len(matrix['rows'])
        for line in (r/'status-pump.log').read_text().splitlines():
            try:status=json.loads(line)
            except ValueError:continue
            progress=status.get('compat_progress',{});key=progress.get('source_image_acquire_request',{}).get('case_id',progress.get('case_id'))
            if key in positions and 'heartbeat_unix' in status:events.append((positions[key],status['heartbeat_unix']))
        for key,cap in private['public_input_capabilities'].items():
            if key not in positions or key in reserved or cap['reference'] in private.get('public_task_image_cache',{}):continue
            folder=WORK/'public-input-cache'/hashlib.sha256(cap['reference'].encode()).hexdigest();proof=folder/'worker_receipt.json';failures=sorted(folder.glob('attempt-*/acquisition_failure.json'))
            if not proof.exists() or archived_rows is None and not failures:continue
            cache=json.loads(proof.read_text());assert cache['cli_verified'] and cache['all_image_blob_sha256_verified'] and cache['reference']==cap['reference']
            if archived_rows is not None:
                row=archived_rows[key]
                assert row['domain']=='swe' and row['model_api_calls']==row['api_tokens']==0
                if row['status']!='excluded_before_model_scoring' or row.get('official_grader_result'):continue
                if not any(reason.startswith(('Public source unavailable:','Verified public source image unavailable','public_task_image_pull_failed')) for reason in row.get('exclusion_reasons',[])):continue
                found.append({'case_id':key,'original_run':r.name,'reference':cap['reference'],'original_full_archive_sha256':archive_proof['sha256'],'original_full_archive_all_members_CLI_verified':True,'original_source_sha256':row['source_sha256'],'original_source_only_failure_without_official_grader_result':True,'whole_CLI_verified_image_sha256':cache['sha256']})
                continue
            assert all(json.loads(p.read_text())['reference']==cap['reference'] and json.loads(p.read_text())['acquisition_failed'] for p in failures)
            passed=[t for ordinal,t in events if ordinal>positions[key] and t+120<proof.stat().st_mtime]
            if passed:found.append({'case_id':key,'original_run':r.name,'reference':cap['reference'],'original_worker_observed_past_case_unix':min(passed),'new_cache_first_positive_local_receipt_unix':proof.stat().st_mtime,'source_failure_records':[str(p.relative_to(WORK)) for p in failures],'whole_CLI_verified_image_sha256':cache['sha256']})
    found=sorted(found,key=lambda x:x['case_id'])[:args.max_cases]
    if len(found)<args.min_cases:
        print(json.dumps({'eligible_unreserved_cases':len(found),'minimum':args.min_cases,'selection_written':False}));return
    record={'schema':'pre-model-source-recovery-selection/v1','selected_unix':time.time(),'case_ids':[x['case_id'] for x in found],'evidence':found,'selection_uses_task_or_model_scores':False,'original_full_archive_consistency_gate_still_required':True,'model_api_calls':0,'api_tokens':0}
    proof=WORK/('source-recovery-selection-'+args.selection_id+'.json');ids_path=WORK/('source-recovery-'+args.selection_id+'-ids.json')
    assert not proof.exists() and not ids_path.exists(),'Never replace a frozen selection'
    proof.write_text(json.dumps(record,indent=2)+'\n');ids_path.write_text(json.dumps(record['case_ids'],indent=2)+'\n')
    print(json.dumps({'selected_cases':len(found),'selection_written':True,'selection_sha256':hashlib.sha256(proof.read_bytes()).hexdigest(),'model_api_calls':0,'api_tokens':0}))


if __name__=='__main__':main()
