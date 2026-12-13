"""Verify completed delivery and remove only scoped transient capabilities/cache."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import time

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev2'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev2'


def main():
    p=argparse.ArgumentParser();p.add_argument('--archive-id',required=True);a=p.parse_args()
    delivery=json.loads((PUBLIC/'delivery_archive.json').read_text())
    assert delivery['object_suffix'].endswith('/'+a.archive_id+'/evidence.tar.gz')
    assert all(delivery[k] is True for k in ('oss_cli_full_readback_verified','all_member_sha256_verified','local_archive_deleted'))
    assert json.loads((WORK/'historical_archive_audit.json').read_text())['historical_archive_count']==884
    assert json.loads((WORK/'historical_metadata_audit.json').read_text())['all_old_object_metadata_unchanged']
    assert json.loads((PUBLIC/'phase2b_acceptance.json').read_text())['status']=='failed'
    storage_run=WORK/'verse-phase2b-rev2-storage-history-20261213-v1'
    storage=json.loads((storage_run/'verified_metadata/history_storage_summary.json').read_text())
    assert storage['exit_code']==0 and storage['objects_verified']==884 and storage['errors']==0
    assert storage['storage_payload_copies_remaining']==0
    shutdown=json.loads((WORK/'stop_loss_process_shutdown.json').read_text())
    assert shutdown['all_own_remote_runs_terminal'] and shutdown['new_prefix_incomplete_multipart_uploads']==0
    removed=[]
    for run in sorted(WORK.glob('verse-phase2b-rev2-*')):
        if not (run/'task.json').exists():continue
        platform=json.loads((run/'platform-check.json').read_text())['platform_status']
        assert platform in ('KILLED','FAILED','SUCCESS','SUCCEEDED','STOPPED','CANCELLED','CANCELED')
        for file in sorted((run/'bundle').glob('private-*.json')):
            assert file.is_file() and not file.is_symlink()
            removed.append({'path':str(file.relative_to(WORK)),'bytes':file.stat().st_size,'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),
                            'kind':'expired_run_transport_capabilities_not_scientific_payload','excluded_from_OSS_and_Git_to_avoid_credential_archival':True})
            file.unlink()
    cache=[]
    for folder in [ROOT/'experiments/round2_verse/phase2b_rev2',WORK]:
        for path in sorted(folder.rglob('__pycache__'),reverse=True):
            assert path.is_dir() and not path.is_symlink()
            cache.append(str(path.relative_to(ROOT)));shutil.rmtree(path)
    heavy=[str(x.relative_to(WORK)) for x in WORK.rglob('*') if x.is_file() and x.suffix in ('.safetensors','.pt','.pth','.parquet','.csv','.bin','.tar','.gz')]
    assert not heavy,heavy
    log_receipts=[]
    for pattern in ('worker-log-cleanup-*.json','delivery-log-cleanup-*.json'):
        for file in WORK.glob(pattern):
            r=json.loads(file.read_text());assert r['applied'] and r['all_planned_paths_removed']
            log_receipts.append({'files_removed':len(r['files']),'bytes_removed':r['bytes'],'source_receipt':file.name})
    result={'schema':'verse-phase2b-rev2-local-cleanup/v1','status':'completed','scope':'new Rev2 artifacts only',
        'model_weights_created_or_downloaded':False,'Mac_image_or_raw_dataset_payloads_retained':0,
        'worker_readback_tar_copies_remaining':0,'delivery_readback_tar_copies_remaining':0,
        'Nebula_storage_audit_temporary_payload_copies_remaining':storage['storage_payload_copies_remaining'],
        'remaining_new_local_heavy_payloads':heavy,'historical_objects_or_files_deleted':False,'new_prefix_incomplete_OSS_multipart_uploads':shutdown['new_prefix_incomplete_multipart_uploads'],
        'original_user_attachment_staged_or_modified':False,'source_and_lightweight_receipts_retained':True,
        'log_cleanup_receipts':log_receipts,'log_files_removed':sum(x['files_removed'] for x in log_receipts),
        'log_bytes_removed':sum(x['bytes_removed'] for x in log_receipts),
        'scoped_temporary_capability_files_removed':len(removed),'capability_files':removed,
        'regenerable_bytecode_cache_directories_removed':cache,'delivery_archive_sha256':delivery['sha256'],
        'all_scientific_payload_or_log_deletions_followed_complete_CLI_SHA_and_member_verification':True,
        'finished_unix':time.time()}
    (PUBLIC/'local_storage_cleanup.json').write_text(json.dumps(result,indent=2)+'\n')
    (WORK/'final_local_cleanup_receipt.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('status','log_files_removed','log_bytes_removed','scoped_temporary_capability_files_removed','remaining_new_local_heavy_payloads')}))


if __name__=='__main__':main()
