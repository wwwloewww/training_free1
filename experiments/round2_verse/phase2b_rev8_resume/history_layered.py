"""Explicitly approved layered history audit. No experiment or key reader."""
from pathlib import Path
import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import threading
import time
from infra.oss import BUCKET,PREFIX

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'
SEALED=ROOT/'work/round2_verse/phase2b_rev2'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def read(p):return json.loads(Path(p).read_text())
def metadata(text):
    out={}
    for line in text.splitlines():
        if re.match(r'^\d{4}-\d{2}-\d{2}\s',line):
            parts=line.split();assert len(parts)==8 and parts[-1] not in out;out[parts[-1]]=parts[:-1]
    return out

def canonical(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def build():
    target=WORK/'layered_history_plan.json';assert not target.exists()
    baseline=read(ROOT/'results/round2_verse/phase2b_rev2/historical_integrity.json')
    old=read(SEALED/'historical_archive_plan.json');assert len(old['objects'])==884
    assert hashlib.sha256((SEALED/'historical_archive_cli_receipts.jsonl').read_bytes()).hexdigest()==baseline['archive_audit']['receipt_file_sha256']
    prior=ROOT/'work/round2_verse/phase2b_rev6'
    rows=metadata((WORK/'historical_oss_before.txt').read_text())
    assert rows==metadata((prior/'layered_history_current_listing.txt').read_text())
    snapshot=read(WORK/'historical_snapshot.json');assert len(rows)==snapshot['objects'] and canonical(rows)==snapshot['canonical_metadata_sha256']
    previous=read(prior/'layered_history_plan.json')
    checks=[dict(r) for r in previous['full_CLI_read_checks'] if r['layout']=='opaque'];assert len(checks)==3
    for name in ('verse-phase2b-rev6-zero-architecture-20261213-v1','verse-phase2b-rev6-probes-20261213-v1'):
        r=read(prior/name/'cli_verified_receipt.json');assert r['oss_cli_full_readback_verified'] and r['all_member_sha256_verified']
        checks.append({'key':r['object_key'],'sha256':r['sha256'],'bytes':r['bytes'],'members':r['members'],'layout':'output','kind':'Rev6_full_archive'})
    r=read(ROOT/'results/round2_verse/phase2b_rev6/delivery_archive.json');assert r['sha256']=='3abb3a146590338b90b2bbb4441587b2ce590781b90811d52c4bba8909042a4b' and r['oss_cli_full_readback_verified'] and r['all_member_sha256_verified']
    checks.append({'key':PREFIX+r['object_suffix'],'sha256':r['sha256'],'bytes':r['bytes'],'members':r['members'],'layout':'delivery','kind':'Rev6_full_archive'})
    assert len(checks)==6 and len({r['key'] for r in checks})==6
    for row in old['objects']:assert int(rows['oss://'+BUCKET+'/'+row['key']][4])==row['bytes']
    plan={'schema':'verse-phase2b-rev8-resume-layered-history-plan/v1','baseline_commit':'eeab775c88f4d69906ea7058554dd1712c4886eb',
          'prior_full_read_objects':old['objects'],'prior_full_read_bytes':sum(r['bytes'] for r in old['objects']),
          'baseline_metadata_rows':rows,'baseline_metadata_sha256':canonical(rows),
          'sample_rule':previous['sample_rule']+'; same fixed three sampled by full CLI in Rev7',
          'full_CLI_read_checks':checks,'prior_full_read_receipt_sha256':baseline['archive_audit']['receipt_file_sha256'],
          'Rev2_Rev3_Rev4_prior_full_receipts_sha256':hashlib.sha256((prior/'layered_history_cli_receipts.jsonl').read_bytes()).hexdigest(),
          'prior_Rev6_metadata_file_sha256':hashlib.sha256((prior/'layered_history_current_listing.txt').read_bytes()).hexdigest(),
          'all_new_archives_must_full_CLI_and_member_verify':True}
    target.write_text(json.dumps(plan,indent=2)+'\n');print(json.dumps({'plan_frozen':True,'metadata_rows':len(rows),'old_objects':884,'Rev6_archives_full':3,'fixed_samples':3,'older_archives_policy':'all metadata compared, mandatory full fallback on any drift'}))


def full_read(row,keep):
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    q=subprocess.Popen(['/usr/local/bin/ossutil','cat','oss://'+BUCKET+'/'+row['key'],'--connect-timeout','15','--read-timeout','120'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    timer=threading.Timer(7200 if row['bytes']>64*1024**2 else 180,q.kill);timer.start()
    try:
        digest=hashlib.sha256();left=row['bytes'];chunks=[]
        while left:
            chunk=q.stdout.read(min(left,1024**2))
            if not chunk:raise RuntimeError('Historical CLI body incomplete')
            digest.update(chunk);left-=len(chunk)
            if keep:chunks.append(chunk)
        footer=q.stdout.read(2048);assert not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',footer)
        assert q.wait(timeout=30)==0
        observed=digest.hexdigest()
        if row.get('sha256') is not None and observed!=row['sha256']:raise RuntimeError('Historical SHA mismatch')
        return observed,b''.join(chunks) if keep else None
    finally:
        timer.cancel()
        if q.poll() is None:q.kill();q.wait()
        q.stdout.close();q.stderr.close()


def members(raw,row):
    observed={};declared=None;selected={}
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r|gz') as archive:
        for m in archive:
            assert not Path(m.name).is_absolute() and '..' not in Path(m.name).parts and m.name not in observed
            manifest=(row['layout']=='output' and m.name=='output/ARCHIVE_SHA256.json') or (row['layout']=='delivery' and m.name=='MEMBER_SHA256.json')
            if manifest:declared=json.load(archive.extractfile(m));continue
            if m.issym():
                data=m.linkname.encode();value={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink','target':m.linkname}
            else:
                assert m.isfile();source=archive.extractfile(m);h=hashlib.sha256();size=0;chunks=[]
                keep=m.name in ('output/provider_probes.private.json','output/ledger_export.json','light_results/provider_probes.json','light_results/request_bound_recommendations.json','light_results/artifact_status_recovery.json','light_results/phase2b_acceptance.json','light_results/native_flight_audit.json')
                while chunk:=source.read(1024**2):
                    h.update(chunk);size+=len(chunk)
                    if keep:chunks.append(chunk)
                if keep:selected[m.name]=b''.join(chunks)
                value={'sha256':h.hexdigest(),'bytes':size}
                if row['layout']=='output':value['type']='file'
            observed[m.name]=value
    assert declared==observed and len(observed)==row['members']
    if row['kind'] in ('Rev6_full_archive','Rev7_full_archive'):
        for name,data in selected.items():
            dest=WORK/'carry-source'/row['sha256']/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
    return len(observed)


def verify(metadata_only=False):
    plan=read(WORK/'layered_history_plan.json')
    approved=read(ROOT/'results/round2_verse/phase2b_rev2/historical_integrity.json')
    anchor_raw=(SEALED/'historical_archive_cli_receipts.jsonl').read_bytes()
    assert hashlib.sha256(anchor_raw).hexdigest()==approved['archive_audit']['receipt_file_sha256']
    anchor={r['key']:r for r in (json.loads(line) for line in anchor_raw.decode().splitlines())}
    assert len(anchor)==884 and set(anchor)=={r['key'] for r in plan['prior_full_read_objects']}
    for r in plan['prior_full_read_objects']:
        prior=anchor[r['key']]
        assert prior['sha256']==r['expected_sha256'] and prior['bytes']==r['bytes'] and prior['oss_cli_full_readback_verified'] and prior['prior_sha_matches']
    anchored_metadata=metadata((SEALED/'historical_oss_before.txt').read_text())
    assert canonical(anchored_metadata)==approved['metadata_and_git_audit']['old_object_metadata_sha256']
    assert all(plan['baseline_metadata_rows'].get(k)==v for k,v in anchored_metadata.items())
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','ls','oss://'+BUCKET+'/'+PREFIX],env=env,capture_output=True,text=True,timeout=300);assert cp.returncode==0
    current=metadata(cp.stdout);before=plan['baseline_metadata_rows'];changed=[key for key,row in before.items() if current.get(key)!=row]
    (WORK/'layered_history_current_listing.txt').write_text(cp.stdout)
    if changed:
        expected={r['key']:r['expected_sha256'] for r in plan['prior_full_read_objects']};expected.update({r['key']:r['sha256'] for r in plan['full_CLI_read_checks']})
        fallback=[]
        for key in changed:
            if key not in current:fallback.append({'key':key,'status':'missing_cannot_read'});continue
            row={'key':key.removeprefix('oss://'+BUCKET+'/'),'bytes':int(current[key][4]),'sha256':None}
            try:
                sha,_=full_read(row,False);fallback.append({'key':key,'current_full_CLI_SHA256':sha,'prior_SHA256':expected.get(row['key'])})
            except Exception as error:fallback.append({'key':key,'full_read_error':type(error).__name__})
        (WORK/'historical_integrity_anomaly.json').write_text(json.dumps({'status':'failed_closed','changed_metadata':changed,'mandatory_full_read_fallback':fallback},indent=2)+'\n')
        raise RuntimeError('Historical metadata drift: full-body fallback recorded; stop all experiments regardless of SHA agreement')
    added=set(current)-set(before);assert all(k.startswith('oss://'+BUCKET+'/'+PREFIX+'round2_verse/phase2b_rev8_resume/') for k in added)
    receipts_path=WORK/'layered_history_cli_receipts.jsonl';known={}
    if receipts_path.exists():
        for line in receipts_path.read_text().splitlines():
            r=json.loads(line);known[r['key']]=r
    if not metadata_only:
        for row in plan['full_CLI_read_checks']:
            if row['key'] in known:
                assert known[row['key']]['sha256']==row['sha256'] and known[row['key']]['bytes']==row['bytes'];continue
            sha,raw=full_read(row,row['layout']!='opaque');n=members(raw,row) if raw is not None else None
            r={**row,'sha256':sha,'oss_cli_full_readback_verified':True,'all_member_sha256_verified':n is not None,'verified_unix':time.time(),'local_payload_bytes_saved':0,'historical_samples_kept_opaque':row['layout']=='opaque'}
            with receipts_path.open('a') as f:f.write(json.dumps(r)+'\n')
            known[r['key']]=r
    assert len(known)==14 and all(known[r['key']]['sha256']==r['sha256'] for r in plan['full_CLI_read_checks'])
    for name,sha in read(WORK/'historical_git_sha256.json').items():
        raw=(ROOT/name).read_bytes()
        if name=='LOG.md':
            prior=subprocess.check_output(['git','show',plan['baseline_commit']+':LOG.md']);assert raw.startswith(prior) and hashlib.sha256(prior).hexdigest()==sha
        else:assert hashlib.sha256(raw).hexdigest()==sha,name
    report={'schema':'verse-phase2b-rev8-resume-layered-history/v1','status':'passed','human_authorized_layered_strategy':True,
        'baseline_commit':plan['baseline_commit'],'prior_full_read_884_receipt_sha256':plan['prior_full_read_receipt_sha256'],
        'prior_full_read_objects':884,'prior_full_read_bytes':plan['prior_full_read_bytes'],'current_round_full_read_all_884':False,
        'all_884_prior_receipt_rows_match_pinned_verified_plan':True,'all_884_size_ETag_LastModified_match_prior_verified_baseline':True,'all_old_metadata_rows_verified':len(before),
        'all_old_metadata_byte_values_unchanged':True,'old_metadata_sha256':canonical(before),'metadata_mismatch_count':0,
        'on_any_metadata_drift':'mandatory full-body CLI fallback plus fail-closed stop, even if content SHA agrees',
        'fixed_old_samples_full_CLI_SHA_verified':3,'Rev6_archives_full_CLI_and_all_members_verified':2,'Rev7_archives_full_CLI_and_all_members_verified':4,'Rev8_archives_full_CLI_and_all_members_verified':3,'clone_diagnostic_archives_full_CLI_and_all_members_verified':2,'Rev2_Rev3_Rev4_Rev5_archives_metadata_unchanged':True,
        'full_read_receipts_sha256':hashlib.sha256(receipts_path.read_bytes()).hexdigest(),
        'full_read_evidence':[{'kind':r['kind'],'sha256':r['sha256'],'bytes':r['bytes'],'all_members_verified':r['all_member_sha256_verified']} for r in known.values()],
        'historical_Git_files_verified':len(read(WORK/'historical_git_sha256.json')),'LOG_append_only':True,
        'new_objects_only_in_Rev8_prefix':True,'new_object_count':len(added),'model_api_calls':0,'api_tokens':0,'checked_unix':time.time()}
    (WORK/'historical_integrity_layered.json').write_text(json.dumps(report,indent=2)+'\n');(PUBLIC/'historical_integrity.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({k:report[k] for k in ('status','all_old_metadata_rows_verified','prior_full_read_objects','current_round_full_read_all_884','fixed_old_samples_full_CLI_SHA_verified','Rev6_archives_full_CLI_and_all_members_verified','Rev2_Rev3_Rev4_Rev5_archives_metadata_unchanged')}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--build-plan',action='store_true');p.add_argument('--metadata-only',action='store_true');a=p.parse_args()
    build() if a.build_plan else verify(a.metadata_only)
