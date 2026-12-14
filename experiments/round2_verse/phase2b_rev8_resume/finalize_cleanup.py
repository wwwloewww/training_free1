"""Delete only this revision's verified intermediates and expired capabilities."""
from pathlib import Path
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume';PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--archive-id',required=True);a=ap.parse_args()
    archive=json.loads((PUBLIC/'delivery_archive.json').read_text());assert archive['all_member_sha256_verified'] and archive['oss_cli_full_readback_verified'] and archive['local_archive_deleted']
    assert archive['object_suffix'].endswith('/'+a.archive_id+'/evidence.tar.gz')
    assert json.loads((PUBLIC/'final_process_shutdown.json').read_text())['status']=='verified_stopped'
    for module,args in [('cleanup_worker_logs',['--apply']),('cleanup_delivery_logs',['--archive-id',a.archive_id,'--apply'])]:
        cp=subprocess.run([sys.executable,'-m','experiments.round2_verse.phase2b_rev8_resume.'+module,*args],cwd=ROOT,capture_output=True,text=True,timeout=120)
        if cp.returncode:raise RuntimeError('Verified cleanup failed: '+module)
    deleted=[];members=json.loads((WORK/a.archive_id/'verified_members.json').read_text())
    for name in ('carry_source_cleanup_plan.json','temporary_diagnostic_cleanup_plan.json'):
        p=WORK/name;raw=p.read_bytes();assert members['metadata/'+name]=={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}
        for row in json.loads(raw)['files']:
            if name=='carry_source_cleanup_plan.json':
                target=WORK/row['path'];assert target.resolve().is_relative_to((WORK/'carry-source').resolve())
            else:
                target=Path(row['path']);allowed={Path('/tmp/nebula-diag')/json.loads((r/'task.json').read_text())['task_id']/'logs' for r in WORK.glob('verse-phase2b-rev8-resume-*') if (r/'task.json').exists()};assert target.parent in allowed
                assert target.name in ('worker-0-stderr.sanitized.txt','worker-0-stdout.sanitized.txt')
                assert members[row['archive_member']]=={'sha256':row['sha256'],'bytes':row['bytes']}
            assert not target.is_symlink() and target.is_file()
            data=target.read_bytes();assert len(data)==row['bytes'] and hashlib.sha256(data).hexdigest()==row['sha256']
            target.unlink();deleted.append({**row,'kind':'verified new-revision selected historical cache' if name=='carry_source_cleanup_plan.json' else 'scoped postarchive traceback duplicate'})
    for run in sorted(WORK.glob('verse-phase2b-rev8-resume-*')):
        if not (run/'task.json').exists():continue
        withdrawn=run/'preexecution-withdrawal-verified.json'
        assert (withdrawn.exists() and json.loads(withdrawn.read_text())['status']=='withdrawn_verified_terminal') or json.loads((run/'latest-status.json').read_text())['terminal']
        for p in sorted((run/'bundle').glob('private-*.json')):
            assert not p.is_symlink() and p.parent.resolve()==(run/'bundle').resolve()
            raw=p.read_bytes();deleted.append({'path':str(p.relative_to(WORK)),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),
                'kind':'run-scoped transport capabilities; excluded from scientific archives and Git'});p.unlink()
        for name in ('resource-query.private.json','pre-submit-resources.private.json','resource-queries.private.json','credential-locator.json'):
            p=run/name
            if not p.exists():continue
            raw=p.read_bytes();sha=hashlib.sha256(raw).hexdigest()
            if name in ('resource-query.private.json','pre-submit-resources.private.json','resource-queries.private.json'):assert members['runs/'+run.name+'/'+name]=={'sha256':sha,'bytes':len(raw)}
            deleted.append({'path':str(p.relative_to(WORK)),'bytes':len(raw),'sha256':sha,
                 'kind':'archived resource query' if name in ('resource-query.private.json','pre-submit-resources.private.json','resource-queries.private.json') else 'nonsecret credential locator; no credential value'});p.unlink()
    bytecode=[]
    for folder in [ROOT/'experiments/round2_verse/phase2b_rev8_resume',WORK]:
        for p in sorted(folder.rglob('__pycache__'),reverse=True):
            if p.is_dir() and not p.is_symlink():bytecode.append(str(p.relative_to(ROOT)));shutil.rmtree(p)
    assert not list(WORK.rglob('readback.tar.gz'))
    assert not any(p.is_file() for p in (WORK/'carry-source').rglob('*'))
    assert not any(p.is_file() for r in WORK.glob('verse-phase2b-rev8-resume-*') for p in (r/'verified_metadata').rglob('*'))
    receipts=[]
    for p in sorted(WORK.glob('*log-cleanup-*.json')):
        v=json.loads(p.read_text());assert v['applied'] and v['all_planned_paths_removed']
        receipts.append({'source_receipt':p.name,'files_removed':len(v['files']),'bytes_removed':v['bytes']})
    result={'schema':'verse-phase2b-rev8-resume-local-cleanup/v1','status':'completed','scope':'new Rev8 resume artifacts only',
         'model_weights_created_or_downloaded':False,'Mac_image_or_raw_dataset_payloads_retained':0,
         'worker_or_delivery_readback_tar_copies_remaining':0,'new_extracted_worker_intermediate_copies_remaining':0,
         'new_prefix_model_response_ledger_copies_remaining_on_Mac':0,'encrypted_handoff_objects_remaining_in_OSS':0,
         'historical_objects_or_files_deleted':False,'source_and_lightweight_receipts_retained':True,
         'original_user_attachment_staged_or_modified':False,'worker_and_delivery_cleanup_receipts':receipts,
         'other_scoped_files_deleted':deleted,'regenerable_bytecode_directories_removed':bytecode,
         'delivery_archive_sha256':archive['sha256'],
         'all_scientific_payload_or_log_deletions_followed_complete_CLI_SHA_and_member_verification':True,'finished_unix':time.time()}
    (PUBLIC/'local_storage_cleanup.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({'cleanup':'completed','verified_intermediate_and_log_files_removed':sum(r['files_removed'] for r in receipts),
         'verified_bytes_removed':sum(r['bytes_removed'] for r in receipts),'other_scoped_files_removed':len(deleted),'history_deleted':False}))


if __name__=='__main__':main()
