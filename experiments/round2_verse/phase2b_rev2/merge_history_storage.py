"""Merge CLI/member-verified storage receipts without rereading payloads locally.

Run only after stopping the Mac audit writer. Historical objects and original
receipts are never changed; each newly appended receipt matches the prior SHA.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import time


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--run-dir',type=Path,required=True);args=parser.parse_args()
    root=Path(__file__).resolve().parents[3];work=root/'work/round2_verse/phase2b_rev2';run=args.run_dir
    if run.resolve().parent!=work.resolve():raise PermissionError('New storage run only')
    outer=json.loads((run/'plan.json').read_text());proof=json.loads((run/'cli_verified_receipt.json').read_text())
    if outer['mode']!='history_readonly_delivery' or not proof['oss_cli_full_readback_verified'] or not proof['all_member_sha256_verified']:
        raise PermissionError('Full storage-worker archive CLI verification required')
    index=json.loads((run/'verified_archive_member_sha256.json').read_text());path=run/'verified_metadata/history_storage_receipts.jsonl';raw=path.read_bytes()
    if index['output/history_storage_receipts.jsonl']!={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'type':'file'}:
        raise PermissionError('Remote receipts changed after full member verification')
    plan=json.loads((work/'historical_archive_plan.json').read_text());expected={row['key']:row for row in plan['objects']}
    target=work/'historical_archive_cli_receipts.jsonl';known={json.loads(line)['key']:json.loads(line) for line in target.read_text().splitlines()}
    added=[]
    for line in raw.decode().splitlines():
        row=json.loads(line);original=expected[row['key']]
        if not all(row.get(key) is True for key in ('prior_sha_matches','oss_cli_full_readback_verified','archive_members_not_extracted','temporary_payload_removed_after_SHA','executed_on_Nebula_Linux')):
            raise PermissionError('Incomplete remote object evidence')
        if row['sha256']!=original['expected_sha256'] or row['bytes']!=original['bytes']:raise RuntimeError('Prior SHA/size changed; do not repair originals')
        if row['key'] in known:
            if row['sha256']!=known[row['key']]['sha256'] or row['bytes']!=known[row['key']]['bytes']:raise RuntimeError('Conflicting duplicate read')
            continue
        row['storage_worker_archive_sha256']=proof['sha256'];row['storage_worker_all_members_CLI_verified']=True
        added.append(row);known[row['key']]=row
    with target.open('a') as handle:
        for row in added:handle.write(json.dumps(row)+'\n')
        handle.flush();os.fsync(handle.fileno())
    complete=set(known)==set(expected)
    merge={'storage_worker_archive_sha256':proof['sha256'],'new_unique_receipts_appended':len(added),
           'known_unique_objects':len(known),'expected_objects':len(expected),'complete':complete,'merged_unix':time.time()}
    (work/'historical_remote_merge_receipt.json').write_text(json.dumps(merge,indent=2)+'\n')
    if complete:
        for key,row in known.items():
            if row['sha256']!=expected[key]['expected_sha256'] or row['bytes']!=expected[key]['bytes']:raise RuntimeError('Historical identity mismatch')
        result={'historical_archive_count':len(known),'whole_archive_bytes':sum(r['bytes'] for r in known.values()),
                'all_prior_sha256_match':True,'all_full_oss_cli_readbacks_verified':True,'archive_members_not_extracted':True,
                'local_payload_bytes_saved':0,'receipt_file_sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
                'Nebula_unique_object_receipts':sum(r.get('executed_on_Nebula_Linux') is True for r in known.values()),
                'storage_worker_archive_sha256':proof['sha256'],'completed_unix':time.time()}
        (work/'historical_archive_audit.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(merge))


if __name__=='__main__':main()
