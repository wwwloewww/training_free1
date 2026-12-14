"""Phase2B-only memory archive with complete OSS CLI/member SHA verification.

Failed gates are valid diagnostic deliveries, never rewritten as acceptance.
Private transport capabilities and unrelated historical files are excluded.
"""
from pathlib import Path
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import time
from infra.oss import bucket, BUCKET, PREFIX

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--archive-id',required=True);args=parser.parse_args()
    if not re.fullmatch(r'delivery-[a-zA-Z0-9-]+',args.archive_id):raise ValueError('Delivery identity')
    if (PUBLIC/'delivery_archive.json').exists():raise ValueError('Never replace a verified delivery')
    acceptance=json.loads((PUBLIC/'phase2b_acceptance.json').read_text())
    if acceptance.get('status') not in ('passed','failed','blocked'):raise ValueError('Explicit terminal acceptance required')
    for run in WORK.glob('verse-phase2b-rev8-resume-*'):
        if not (run/'task.json').exists():continue
        status=json.loads((run/'latest-status.json').read_text()) if (run/'latest-status.json').exists() else {}
        platform=json.loads((run/'platform-check.json').read_text()) if (run/'platform-check.json').exists() else {}
        if not status.get('terminal') and platform.get('platform_status') not in ('FAILED','SUCCESS','SUCCEEDED','CANCELLED','CANCELED','STOPPED','KILLED'):
            raise PermissionError('Submitted worker is not terminal: '+run.name)
        if status.get('terminal') and not (run/'cli_verified_receipt.json').exists():raise PermissionError('Worker archive not full CLI/member verified')
    for folder in (WORK/'public-input-cache').glob('*'):
        if (folder/'acquire.intent.json').exists() and not any((folder/name).exists() for name in ('worker_receipt.json','acquisition_failure.json','stop_loss_interruption.json')):
            raise PermissionError('Public acquisition still active')
    entries={};cleanup=[]
    def add(name,data):
        if name in entries or Path(name).is_absolute() or '..' in Path(name).parts:raise ValueError('Archive member collision/path')
        # The cache-redaction unit uses the literal invalid six-character
        # signature "secret" at example.invalid and asserts its removal.
        # Preserve executed source bytes while excluding only that exact fake
        # token from this heuristic; real signed capabilities remain forbidden.
        scan=data.replace(b'Signature=secret',b'[synthetic invalid signature fixture]')
        if re.search(rb'(?:OSSAccessKeyId|SecurityToken|Signature)=[A-Za-z0-9%+/]|LTAI[A-Za-z0-9]{16,}',scan):
            raise PermissionError('Credential/capability-like payload refused')
        entries[name]=data
    def log(name,path):
        raw=path.read_bytes();text=re.sub(r'https?://\S+','[redacted temporary URL]',raw.decode(errors='replace'))
        text=re.sub(r'LTAI[A-Za-z0-9]{16,}','[redacted cloud identity]',text)
        text=re.sub(r'(?i)(VERSE_BROKER_CAPABILITY[= :]+)[0-9a-f]{64}',r'\1[redacted role capability]',text)
        text=re.sub(r'sk-[A-Za-z0-9_-]{16,}','[redacted credential]',text)
        data=text.encode();add(name,data)
        cleanup.append({'local_path':str(path.relative_to(WORK)),'original_sha256':hashlib.sha256(raw).hexdigest(),
                        'original_bytes':len(raw),'archive_member':name,'archived_sha256':hashlib.sha256(data).hexdigest(),
                        'temporary_URL_redaction':True,'unrestricted_environment_log':False})
    for folder,prefix in [(ROOT/'experiments/round2_verse/phase2b_rev8_resume','source'),(PUBLIC,'light_results')]:
        for path in sorted(folder.rglob('*')):
            if not path.is_file() or '__pycache__' in path.parts or path.name=='delivery_archive.json':continue
            if path.is_symlink() or path.suffix not in ('.py','.json','.jsonl','.md','.txt','.diff','.patch'):raise PermissionError('Unreviewed delivery payload')
            add(prefix+'/'+str(path.relative_to(folder)),path.read_bytes())
    metadata=('CURRENT_STATE.json','historical_archive_audit.json','historical_archive_cli_receipts.jsonl',
        'historical_archive_plan.json','historical_metadata_audit.json','historical_git_sha256.json',
        'historical_oss_before.txt','historical_oss_current.txt','historical_snapshot.json',
        'storage_helper_source_review.json','imo_input_restore_plan.json','extended_pool_source.json',
        'id_parquet_cache_receipt.json','harbor_source_access_block.json','prior_storage_member_index_diagnostic.json',
        'STOP_LOSS.json','stop_loss_process_shutdown.json','stop_loss_multipart_cleanup_plan.json','stop_loss_multipart_cleanup.json',
        'historical_read_concurrency_transition.json','fixed_g_hygiene_audit.initial.json','pre_delivery_remote_head.json',
        'pre_delivery_executed_snapshot_audit.json','pre_delivery_hygiene.json','ossutil_linux_cache_receipt.json',
        'historical_remote_merge_receipt.json','storage_transport_diagnostics.json',
        'rev2_source_review.json','oci_label_preexecution_review.json','static_binding_review.json','pre-gate-historical-source-check.json','failure_source_identity.json')
    metadata += ('pre_gate_source_review.json','upstream_tool_choice_audit.json','human_authorization.txt','layered_history_plan.json','layered_history_cli_receipts.jsonl',
        'historical_integrity_layered.json','layered_history_current_listing.txt','historical_integrity_anomaly.json',
        'future_swe_slice_plan.json','future_swe_source_plan.json','future_imo_calibration_plan.json','static-preflight-source.json','final_process_shutdown.json','final_hygiene.json','codec_core_v2.patch','carry_source_cleanup_plan.json','temporary_diagnostic_cleanup_plan.json','historical_ledger_reference.json')
    metadata += ('resume_authorization_and_freeze.json','approved_policy_source_overrides.json','approved_budget_policy_sha256.txt','budget_cost_evidence.json','budget_adjustment_proposal.reviewed.json','CONTINUATION.md')
    for gate in sorted((WORK/'gates').glob('*.json')):add('metadata/gates/'+gate.name,gate.read_bytes())
    for name in metadata:
        if (WORK/name).is_file():add('metadata/'+name,(WORK/name).read_bytes())
    for path in sorted(WORK.glob('*log-cleanup-*.json')):add('metadata/'+path.name,path.read_bytes())
    for path in sorted(WORK.glob('local_storage_inventory*.json')):add('metadata/'+path.name,path.read_bytes())
    for path in sorted(WORK.glob('historical_read_concurrency_transition-*.json')):add('metadata/'+path.name,path.read_bytes())
    for path in sorted((WORK/'storage-only-source-versions').glob('*.py')):add('metadata/storage-source-versions/'+path.name,path.read_bytes())
    supporting=WORK/'harbor-client-source'
    for path in sorted(supporting.rglob('*')):
        if path.is_file() and not path.is_symlink() and path.suffix in ('.py','.json','.txt','.toml'):
            add('supporting-public-source/'+str(path.relative_to(supporting)),path.read_bytes())
    for name in ('upstream-choice-audit','upstream-evaluator-sources'):
        for path in sorted((WORK/name).rglob('*.py')):
            assert path.is_file() and not path.is_symlink()
            add('supporting-public-source/'+name+'/'+str(path.relative_to(WORK/name)),path.read_bytes())
    for folder in sorted(WORK.glob('verse-phase2b-rev8-resume-*')):
        if not (folder/'task.json').is_file():continue
        prefix='runs/'+folder.name+'/'
        for name in ('task.json','submit.intent.json','latest-status.json','platform-check.json','cli_verified_receipt.json','verified_archive_member_sha256.json','resource-precheck-summary.json','preexecution-withdrawal-verified.json','preexecution_withdrawal.json','preexecution-observed-status.json','failure_diagnostics.private.json','fixture_g.diff','startup-diagnostic-sanitized.json','credential-handoff-receipt.json','resource-query.private.json','pre-submit-resources.private.json','static-preflight.json','smoke_g.private.diff','artifact_status_recovery.json','original-pre-recovery-status.json','scoped_role_log_readback.json','failed_build_diagnostic.json','resource-queries.private.json'):
            if (folder/name).is_file():add(prefix+name,(folder/name).read_bytes())
        if (folder/'actor_failure_metadata.json').is_file():add(prefix+'actor_failure_metadata.json',(folder/'actor_failure_metadata.json').read_bytes())
        for path in sorted(folder.glob('postarchive-worker-0-*.sanitized.txt')):
            log(prefix+path.name,path)
        for name in ('submission.log','status-pump.log','resource-query.txt','preexecution-stop.log'):
            if (folder/name).is_file():log(prefix+name+'.redacted.txt',folder/name)
        for path in sorted((folder/'verified_metadata').rglob('*')):
            if path.is_file() and path.name.endswith(('.log','.stdout.txt','.stderr.txt')):
                log(prefix+'verified_log_copies/'+str(path.relative_to(folder/'verified_metadata'))+'.redacted.txt',path)
        plan=json.loads((folder/'plan.json').read_text());manifest=plan['source_manifest'];add(prefix+'source-manifest.json',json.dumps(manifest,indent=2).encode())
        mapping={}
        for name,expected in sorted(manifest['files'].items()):
            if Path(name).is_absolute() or '..' in Path(name).parts or Path(name).name.startswith('private-'):raise PermissionError('Private source path')
            data=(folder/'bundle'/name).read_bytes()
            if hashlib.sha256(data).hexdigest()!=expected:raise PermissionError('Executed source snapshot changed')
            member='source_blobs/'+expected
            if member not in entries:add(member,data)
            elif entries[member]!=data:raise ValueError('Source blob collision')
            mapping[name]=member
        add(prefix+'FILE_BLOBS.json',json.dumps(mapping,sort_keys=True,indent=2).encode())
    for folder in sorted((WORK/'public-input-cache').glob('*')):
        if not folder.is_dir():continue
        for path in sorted(folder.rglob('*')):
            if not path.is_file() or path.is_symlink():continue
            relative=path.relative_to(folder)
            if path.suffix=='.json':add('input-cache/'+folder.name+'/'+str(relative),path.read_bytes())
            elif path.name=='transfer.log':log('input-cache/'+folder.name+'/'+str(relative)+'.redacted.txt',path)
    add('metadata/local_log_copies.json',json.dumps(cleanup,indent=2).encode())
    members={name:{'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)} for name,data in entries.items()}
    if sum(r['bytes'] for r in members.values())>100*1024**2:raise ValueError('Unexpected heavy delivery payload')
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w:gz') as archive:
        for name,data in [*entries.items(),('MEMBER_SHA256.json',json.dumps(members,sort_keys=True,indent=2).encode())]:
            item=tarfile.TarInfo(name);item.size=len(data);item.mode=0o644;item.mtime=0;archive.addfile(item,io.BytesIO(data))
    payload=buffer.getvalue();sha=hashlib.sha256(payload).hexdigest();size=len(payload)
    key=PREFIX+'round2_verse/phase2b_rev8_resume/'+args.archive_id+'/evidence.tar.gz';store=bucket();store.session.session.trust_env=False
    if store.object_exists(key):raise ValueError('Never overwrite an OSS delivery')
    folder=WORK/args.archive_id;folder.mkdir(exist_ok=False)
    (folder/'upload-intent.json').write_text(json.dumps({'key':key,'sha256':sha,'bytes':size})+'\n')
    store.put_object(key,payload);del payload;buffer.close()
    target=folder/'readback.tar.gz';checkpoint=folder/('cli-checkpoint-'+str(time.time_ns()))
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    result=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+BUCKET+'/'+key,str(target),'-f','--checkpoint-dir',str(checkpoint),
        '--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=600)
    if result.returncode or target.stat().st_size!=size or hashlib.sha256(target.read_bytes()).hexdigest()!=sha:raise RuntimeError('Full OSS delivery readback failed; do not clean local files')
    found={};declared=None
    with tarfile.open(target,'r|gz') as archive:
        for item in archive:
            if not item.isfile() or item.name in found:raise ValueError('Archive member type/collision')
            data=archive.extractfile(item).read()
            if item.name=='MEMBER_SHA256.json':declared=json.loads(data)
            else:found[item.name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
    if found!=members or declared!=members:raise RuntimeError('Delivery member SHA verification failed')
    (folder/'verified_members.json').write_text(json.dumps(found,sort_keys=True,indent=2)+'\n')
    (folder/'local_log_copies.json').write_bytes(entries['metadata/local_log_copies.json']);target.unlink()
    receipt={'object_suffix':key.removeprefix(PREFIX),'sha256':sha,'bytes':size,'members':len(members),
             'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True,'archive_generated_in_memory':True,
             'local_archive_deleted':True,'source_versions_deduplicated_by_SHA_without_omission':True,
             'acceptance_status':acceptance['status'],'post_archive_metadata_and_cleanup_reports_published_separately_in_git':True}
    (PUBLIC/'delivery_archive.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))


if __name__=='__main__':main()
