"""Explicitly allowlisted code/light evidence archival, then full OSS CLI SHA.

No private capability/config, credential, task body, image, unrestricted platform
environment or old ledger is copied. Original heavy worker outputs already have
their own immutable OSS archives. This package links their validated receipts.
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
from infra.oss import bucket,BUCKET,PREFIX

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'work/round2_verse/phase2a'
PUBLIC=ROOT/'results/round2_verse/phase2a_preflight'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--archive-id',required=True);args=ap.parse_args()
    assert re.fullmatch('delivery-[A-Za-z0-9-]+',args.archive_id)
    assert not (PUBLIC/'delivery_archive.json').exists()
    pool=json.loads((PUBLIC/'compatibility_freeze.json').read_text());assert pool['summary']['full_coverage']
    units=json.loads((PUBLIC/'unit_tests.json').read_text());assert units['passed'] and units['tests_run']==51
    for run in WORK.glob('verse-phase2a-*'):
        if not (run/'task.json').exists():continue
        status=json.loads((run/'latest-status.json').read_text())
        platform=json.loads((run/'platform-check.json').read_text()) if (run/'platform-check.json').exists() else {}
        assert status.get('terminal') or platform.get('platform_status') in ('FAILED','SUCCEEDED','CANCELLED'),'Submitted worker still active: '+run.name
    for intent in (WORK/'public-input-cache').glob('*/acquire.intent.json'):
        assert intent.with_name('worker_receipt.json').exists() or intent.with_name('acquisition_failure.json').exists(),'Public input acquisition still active: '+intent.parent.name
    entries={};local_log_copies=[]
    def add(name,data):
        assert name not in entries and '..' not in Path(name).parts and not name.startswith('/')
        assert not re.search(rb'(?:OSSAccessKeyId|SecurityToken|Signature)=[A-Za-z0-9%+/]',data),'Signed capability found; archive refused'
        assert not re.search(rb'LTAI[A-Za-z0-9]{16,}',data),'Cloud credential-like string found; archive refused'
        entries[name]=data
    def add_log(name,path):
        original=path.read_bytes();text=re.sub(r'https?://\S+','[redacted log URL]',original.decode())
        text=re.sub(r'LTAI[A-Za-z0-9]{16,}','[redacted credential]',text)
        add(name,text.encode())
        record={'local_path':str(path.relative_to(WORK)),'original_sha256':hashlib.sha256(original).hexdigest(),'original_bytes':len(original),'archive_member':name,'archived_sha256':hashlib.sha256(text.encode()).hexdigest(),'temporary_urls_and_credential_like_ids_redacted':True,'unrestricted_platform_environment_log':False}
        add(name+'.redaction.json',json.dumps(record,indent=2).encode());local_log_copies.append(record)
    for folder,prefix in [(ROOT/'experiments/round2_verse','source'),(PUBLIC,'light_results')]:
        for path in sorted(folder.rglob('*')):
            if not path.is_file() or '__pycache__' in path.parts:continue
            assert not path.is_symlink()
            if path.suffix not in ('.py','.json','.jsonl','.txt','.md','.yaml','.patch'):continue
            if path.name in ('VERSE_PREFLIGHT_REPORT.json','VERSE_PREFLIGHT_REPORT.md','delivery_archive.json'):continue
            add(prefix+'/'+str(path.relative_to(folder)),path.read_bytes())
    for name in ['historical_archive_audit.json','historical_archive_cli_receipts.jsonl','historical_metadata_audit.json','historical_git_sha256.json','historical_oss_before.txt','historical_oss_current.txt','recovered_environment_cache.json','qualification_replacements.json','storage_acceleration_readonly_check.json']:
        add('metadata/'+name,(WORK/name).read_bytes())
    for path in sorted(WORK.glob('worker-log-cleanup-*.json')):add('metadata/'+path.name,path.read_bytes())
    for path in sorted(WORK.glob('local_storage_inventory*.json')):add('metadata/'+path.name,path.read_bytes())
    for path in sorted(WORK.glob('precommit_core_audit-*.json')):add('metadata/'+path.name,path.read_bytes())
    for path in sorted(WORK.glob('platform-terminal-audit-*.json')):add('metadata/'+path.name,path.read_bytes())
    for pattern in ('host_interruption_audit-*.json','host-interruption-recovery-*.json'):
        for path in sorted(WORK.glob(pattern)):add('metadata/'+path.name,path.read_bytes())
    for path in sorted((WORK/'source-transport-versions').rglob('*')):
        if path.is_file():add('metadata/source-transport-versions/'+str(path.relative_to(WORK/'source-transport-versions')),path.read_bytes())
    add('metadata/redirect_cache_range_probe.json',(WORK/'redirect_cache_range_probe.json').read_bytes())
    run_index=[]
    for folder in sorted(WORK.glob('verse-phase2a-*')):
        if not folder.is_dir() or not (folder/'task.json').exists():continue
        base='metadata/runs/'+folder.name+'/'
        for name in ['task.json','submit.intent.json','latest-status.json','platform-check.json','cli_verified_receipt.json','platform_failure_diagnostic.json']:
            if (folder/name).exists():add(base+name,(folder/name).read_bytes())
        for path in sorted(folder.glob('readback_failure-*.json')):add(base+path.name,path.read_bytes())
        for path in sorted(folder.glob('public-source-helper-*.json')):add(base+path.name,path.read_bytes())
        # These are our scoped coordinator/CLI submission logs, not unrestricted
        # platform environment logs. Preserve the timing evidence behind source
        # recovery selections; remove any temporary URLs before archiving.
        logs=[folder/'status-pump.log',folder/'submission.log',folder/'resource-query.txt',*sorted(folder.glob('public-source-helper-*.log'))]
        for path in logs:
            if not path.exists():continue
            add_log(base+'logs/'+path.name+'.redacted.txt',path)
        for path in sorted(folder.glob('image-cli-*.json')):add(base+path.name,path.read_bytes())
        for path in sorted((folder/'case-cli-receipts').glob('*.json')):add(base+'case-cli-receipts/'+path.name,path.read_bytes())
        if (folder/'verified-case-index.json').exists():add(base+'verified-case-index.json',(folder/'verified-case-index.json').read_bytes())
        plan=json.loads((folder/'plan.json').read_text());add(base+'source-manifest.json',json.dumps(plan['source_manifest'],indent=2).encode())
        private=json.loads((folder/'bundle/private-offline.json').read_text())
        scope_keys=('mode','model_calls_allowed','hard_token_budget','stage1c_authorized','verse_remote_api_authorized','compat_scope','compat_domain','compat_shards','compat_shard','compat_case_ids')
        add(base+'offline-config-scope.json',json.dumps({k:private[k] for k in scope_keys if k in private},indent=2).encode())
        # Preserve the actual uncommitted source version used by every attempt,
        # including failed prototypes. Signed capability files are absent from
        # the public manifest and are never read into this archive.
        snapshot_index={}
        for name,expected_sha in sorted(plan['source_manifest']['files'].items()):
            assert not Path(name).is_absolute() and '..' not in Path(name).parts and not Path(name).name.startswith('private-')
            data=(folder/'bundle'/name).read_bytes();assert hashlib.sha256(data).hexdigest()==expected_sha
            blob='metadata/source_blobs/sha256/'+expected_sha
            if blob in entries:assert entries[blob]==data,'SHA collision or inconsistent snapshot'
            else:add(blob,data)
            snapshot_index[name]=blob
        assert set(snapshot_index)==set(plan['source_manifest']['files'])
        add(base+'source_snapshot/FILE_BLOBS.json',json.dumps(snapshot_index,sort_keys=True,indent=2).encode())
        platform=json.loads((folder/'platform-check.json').read_text()) if (folder/'platform-check.json').exists() else {}
        business=json.loads((folder/'latest-status.json').read_text()) if (folder/'latest-status.json').exists() else {}
        run_index.append({'run_id':folder.name,'platform_status':platform.get('platform_status'),'business_status':business.get('status'),'business_terminal':bool(business.get('terminal')),'has_full_archive_receipt':(folder/'cli_verified_receipt.json').exists(),'has_platform_failure_diagnostic':(folder/'platform_failure_diagnostic.json').exists()})
    add('metadata/run_index.json',json.dumps(run_index,indent=2).encode())
    add('metadata/source_layout.json',json.dumps({'schema':'full-source-snapshots/v1','deduplication':'identical bytes stored once by SHA256; no file/version omitted','per_run_source_hashes':'metadata/runs/<run_id>/source-manifest.json','per_run_file_to_blob_index':'metadata/runs/<run_id>/source_snapshot/FILE_BLOBS.json','blob_path':'metadata/source_blobs/sha256/<file_sha256>','restore':'For every path in the run index, copy its referenced blob bytes to that path; verify against that run source-manifest files SHA256.'},indent=2).encode())
    for parent in ('public-image-cache','public-input-cache'):
        for folder in sorted((WORK/parent).glob('*')):
            if not folder.is_dir():continue
            for name in ['source_identity.json','manifest.json','producer_receipt.json','cli_verified_receipt.json','worker_receipt.json','acquisition_failure.json','verified_blob_ranges.json']:
                if (folder/name).exists():add('metadata/'+parent+'/'+folder.name+'/'+name,(folder/name).read_bytes())
            if (folder/'transfer.log').exists():
                add_log('metadata/'+parent+'/'+folder.name+'/transfer.redacted.txt',folder/'transfer.log')
            for prior in sorted(folder.glob('attempt-*')):
                if not prior.is_dir():continue
                for name in ['acquire.intent.json','acquisition_failure.json','source_identity.json','manifest.json','transfer.log']:
                    path=prior/name
                    if not path.exists():continue
                    member='metadata/'+parent+'/'+folder.name+'/'+prior.name+'/'+name.removesuffix('.log')+('.redacted.txt' if name.endswith('.log') else '')
                    if name=='transfer.log':add_log(member,path)
                    else:add(member,path.read_bytes())
            for saved in sorted(folder.glob('host-interruption-*')):
                if saved.is_dir():
                    for path in sorted(saved.glob('*.json')):add('metadata/'+parent+'/'+folder.name+'/'+saved.name+'/'+path.name,path.read_bytes())
    add('metadata/local_log_copies.json',json.dumps(local_log_copies,indent=2).encode())
    members={name:{'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)} for name,data in entries.items()}
    assert sum(x['bytes'] for x in members.values())<64*1024**2,'Unexpected heavy payload in light evidence package'
    folder=WORK/args.archive_id;folder.mkdir(exist_ok=False);local=folder/'evidence.tar.gz'
    with tarfile.open(local,'w:gz') as archive:
        for name,data in entries.items():
            item=tarfile.TarInfo(name);item.size=len(data);item.mtime=0;item.mode=0o644;archive.addfile(item,io.BytesIO(data))
        data=json.dumps(members,sort_keys=True,indent=2).encode();item=tarfile.TarInfo('MEMBER_SHA256.json');item.size=len(data);item.mtime=0;archive.addfile(item,io.BytesIO(data))
    expected=hashlib.sha256(local.read_bytes()).hexdigest();size=local.stat().st_size
    key=PREFIX+'round2_verse/phase2a/'+args.archive_id+'/evidence.tar.gz';store=bucket();store.session.session.trust_env=False;assert not store.object_exists(key)
    store.put_object_from_file(key,str(local));readback=folder/'readback.tar.gz'
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    checkpoint=folder/'oss-cli-readback-checkpoint'
    cp=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+BUCKET+'/'+key,str(readback),'-f','--checkpoint-dir',str(checkpoint.resolve()),'--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=360)
    assert cp.returncode==0 and readback.stat().st_size==size and hashlib.sha256(readback.read_bytes()).hexdigest()==expected
    found={};declared=None
    with tarfile.open(readback,'r|gz') as archive:
        for member in archive:
            assert member.isfile()
            data=archive.extractfile(member).read()
            if member.name=='MEMBER_SHA256.json':declared=json.loads(data);continue
            assert member.name not in found;found[member.name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
    assert declared==found==members
    (folder/'verified_members.json').write_text(json.dumps(found,sort_keys=True,indent=2)+'\n')
    (folder/'local_log_copies.json').write_bytes(entries['metadata/local_log_copies.json'])
    local.unlink();readback.unlink()
    receipt={'object_suffix':key.removeprefix(PREFIX),'sha256':expected,'bytes':size,'members':len(members),'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True,'local_archive_deleted':True,'contains_code_light_evidence_only':True,'final_report_and_post_upload_history_audit_published_in_git_separately':True,'model_api_calls':0,'api_tokens':0}
    (PUBLIC/'delivery_archive.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt))


if __name__=='__main__':main()
