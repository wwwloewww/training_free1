"""Read-only recovery of an uploaded artifact after final status callback fails.

Does not run or repair a probe, retry a model, alter scores, change a ledger,
replace an OSS object, or assert that the failed platform task succeeded.
The local terminal receipt is derived from the original verified worker_summary.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import tarfile
import time

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'

def main():
    raise PermissionError("Rev8 uses accepted full Gate1 carry only; use finalize_carry, never mutate or recreate old probe evidence")
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);a=ap.parse_args();r=a.run_dir
    assert r.resolve().parent==WORK.resolve()
    plan=json.loads((r/'plan.json').read_text());original=(r/'latest-status.json').read_bytes();state=json.loads(original)
    assert not state.get('terminal') and plan['stage']=='2B-1'
    assert json.loads((r/'platform-check.json').read_text())['platform_status']=='FAILED'
    assert not (r/'artifact_status_recovery.json').exists()
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    target=r/'postarchive-recovery-readback.tar.gz';checkpoint=r/'cli-checkpoints'/('recovery-'+str(time.time_ns()))
    cp=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+plan['bucket']+'/'+plan['results_key'],str(target),'-f','--checkpoint-dir',str(checkpoint.resolve()),'--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=360)
    assert cp.returncode==0,'Recovery CLI transfer failed; diagnostic body suppressed'
    sha=hashlib.sha256(target.read_bytes()).hexdigest();size=target.stat().st_size
    observed={};declared=None;selected={};wanted={'output/worker_summary.json','output/ledger_export.json','output/provider_probes.private.json','output/ledger_carry_receipt.json','output/historical_ledger_rows_unchanged.json','output/reviewed-source-snapshot/source-manifest.json'}
    with tarfile.open(target,'r|gz') as tar:
        for m in tar:
            parts=Path(m.name).parts;assert parts[0]=='output' and '..' not in parts and m.name not in observed
            if m.name=='output/ARCHIVE_SHA256.json':declared=json.load(tar.extractfile(m));continue
            assert m.isfile() or m.issym()
            if m.issym():
                data=m.linkname.encode();value={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink','target':m.linkname}
            else:
                f=tar.extractfile(m);h=hashlib.sha256();count=0;chunks=[]
                while chunk:=f.read(1024**2):
                    h.update(chunk);count+=len(chunk)
                    if m.name in wanted:chunks.append(chunk)
                value={'sha256':h.hexdigest(),'bytes':count,'type':'file'}
                if m.name in wanted:selected[m.name]=json.loads(b''.join(chunks))
            observed[m.name]=value
    assert observed==declared and set(selected)==wanted
    submitted=plan['source_manifest'];snapshot=selected['output/reviewed-source-snapshot/source-manifest.json'];assert snapshot==submitted
    for name,expected in submitted['files'].items():assert observed['output/reviewed-source-snapshot/'+name]['sha256']==expected
    worker=selected['output/worker_summary.json'];ledger=selected['output/ledger_export.json'];probes=selected['output/provider_probes.private.json']
    assert worker['mode']==plan['mode'] and worker['credential_nonce']==plan['credential_nonce'] and worker['phase']=='2B-1'
    assert worker['exit_code'] in (0,1) and worker['model_api_calls']==len(ledger['events']) and worker['api_tokens']==ledger['confirmed_tokens']
    assert len(ledger['events'])>=885 and sum(e['used'] or 0 for e in ledger['events'][:885])==1974025
    carry=selected['output/ledger_carry_receipt.json'];preserved=selected['output/historical_ledger_rows_unchanged.json']
    assert carry['prior_calls']==885 and carry['prior_unknown_reservations']==300000 and preserved['historical_rows_unchanged'] is True and preserved['historical_rows_sha256']==carry['historical_event_rows_sha256']
    assert sum(e['reserved'] for e in ledger['events'][:885] if e['state'] in ('pending','unknown'))==300000
    records=sum(name.startswith('output/provider-responses/') and name.endswith('.json') for name in observed)
    assert records==len(ledger['events'])-885
    artifact={'sha256':sha,'bytes':size,'members':len(observed)}
    receipt={'schema':'verse-phase2b-rev8-resume-postarchive-status-recovery/v1','task_id':json.loads((r/'task.json').read_text())['task_id'],
        'official_platform_status':'FAILED','platform_failure_after_archive_upload':True,'error_type':'AttributeError: __enter__',
        'root_cause':'Status closure RLock name lock was rebound to the carried solver-lock dict; final status callback failed after successful artifact PUT.',
        'worker_scientific_exit_code':worker['exit_code'],'primary_gate_reported_by_original_worker':probes['primary_gate_passed'],
        'original_status_local_normalized_sha256':hashlib.sha256(original).hexdigest(),'artifact':artifact,
        'full_OSS_CLI_readback_verified':True,'all_member_SHA_verified':True,'entire_executed_source_snapshot_matches_submitted_manifest':True,
        'historical_885_rows_and_300K_reservation_preserved':True,'observed_new_provider_requests':records,
        'model_requests_replayed':0,'model_responses_or_scores_or_ledger_rows_modified':False,'original_OSS_status_object_replaced':False,
        'local_receipt_only_reconstructed_from_original_verified_worker_summary':True,'recovered_unix':time.time()}
    (r/'original-pre-recovery-status.json').write_bytes(original)
    recovered={**worker,'artifact':artifact,'terminal':True,'postarchive_status_recovered':True,'official_platform_status':'FAILED','postarchive_status_recovery':'artifact_status_recovery.json'}
    (r/'latest-status.json').write_text(json.dumps(recovered,indent=2)+'\n')
    for path in (r/'artifact_status_recovery.json',PUBLIC/'artifact_status_recovery.json'):path.write_text(json.dumps(receipt,indent=2)+'\n')
    target.unlink()
    print(json.dumps({'artifact_recovered':True,'artifact_sha256':sha,'members':len(observed),'original_worker_scientific_exit_code':worker['exit_code'],'primary_gate_reported':probes['primary_gate_passed'],'new_provider_calls':records,'new_model_requests_executed_by_recovery':0,'official_platform_status':'FAILED'}))

if __name__=='__main__':main()
