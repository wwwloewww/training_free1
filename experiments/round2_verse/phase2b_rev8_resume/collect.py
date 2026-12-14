"""OSS CLI full readback and member hashing; never execute or extract task code."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import tarfile
import time


def main():
    p=argparse.ArgumentParser();p.add_argument('--run-dir',type=Path,required=True);a=p.parse_args();r=a.run_dir
    plan=json.loads((r/'plan.json').read_text());status=json.loads((r/'latest-status.json').read_text());assert status.get('terminal')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    target=r/'readback.tar.gz'
    checkpoint=r/'cli-checkpoints'/('full-'+str(time.time_ns()));checkpoint.parent.mkdir(exist_ok=True)
    cp=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+plan['bucket']+'/'+plan['results_key'],str(target),'-f','--checkpoint-dir',str(checkpoint.resolve()),'--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=360)
    if cp.returncode:
        diagnostic=(cp.stdout+cp.stderr).decode(errors='replace')[-6000:]
        diagnostic=re.sub(r'https?://\S+','[redacted URL]',diagnostic)
        diagnostic=re.sub(r'LTAI[A-Za-z0-9]{16,}','[redacted credential]',diagnostic)
        diagnostic=re.sub(r'(?i)((?:SecurityToken|AccessKeySecret|Authorization|x-oss-security-token)\s*[:=]\s*)\S+',r'\1[redacted]',diagnostic)
        (r/('readback_failure-'+str(time.time_ns())+'.json')).write_text(json.dumps({'oss_cli_exit_code':cp.returncode,'sanitized_diagnostic':diagnostic,'local_partial_bytes':target.stat().st_size if target.exists() else 0,'original_OSS_archive_modified':False,'model_api_calls':0,'api_tokens':0},indent=2)+'\n')
    assert cp.returncode==0,'Private OSS transfer error suppressed'
    sha=hashlib.sha256()
    with target.open('rb') as f:
        while chunk:=f.read(1024**2):sha.update(chunk)
    assert sha.hexdigest()==status['artifact']['sha256'] and target.stat().st_size==status['artifact']['bytes']
    seen={};declared=None;selected={};failed_actors=[]
    safe_names={'public_cdn_transfer_probe.json','optimizer.json','executor.json','executor-1.json','executor-2.json','EPHEMERAL_OMISSIONS.json','rejections.json','ledger_export.json','public_task_image_pull.log','official_task_image_build.log','official_grader_dependency_cache_build.log','image_inspect.log','imported_image_inspect.log','driver.log','grader_cache_recipe.json','s0-init.stderr.txt','s0-init.stdout.txt','executor-rail-1.stderr.txt','executor-rail-2.stderr.txt','compat.log','compatibility_matrix.json','compatibility_summary.json','compat_progress.json','case_result.json','qualification.json','image_cache_request.json','image_cli_receipt.json','worker_summary.json','public_task_sources.json','swe_metadata.json','swe_train_artifact_census.json','swe_val_artifact_census.json','tb_train_artifact_census.json','tb_val_artifact_census.json','unit_tests.json','dual_rail_evidence.json','s0_tree_manifest.json','network_probes.json','swe_records_index.json','tb_blueprints.json','asset_progress.json','unit.stderr.txt','tests.log','assets.log','unit.stdout.txt','rootless_setup_evidence.json','setup.log','wisdom.stderr.txt','optimizer-rail.stderr.txt','swe_api_mirror.json'}
    safe_names.update({'unit_tests_2b.new.json','phase2b_rev8_resume_dual_rail_fixture.json','phase2b_rev8_resume-units.stdout.txt','phase2b_rev8_resume-units.stderr.txt','phase2b_rev8_resume-fixture-cycle.log','phase2b_rev8_resume-setup.log','phase2b_rev8_resume-s0-init.stdout.txt','phase2b_rev8_resume-s0-init.stderr.txt'})
    safe_names.update({'PID_isolation.json','actor_result.json','UID_negative_isolation.json','s0_integrity_pre_call.json','imo_uid_staging.json'})
    safe_names.update({'provider_probes.private.json','client_dispatches.json','carry_over_receipt.json','episode_telemetry-swe.private.json','episode_telemetry-imo.private.json','probe_summary.json','probe_result.json','model_catalog.json','production-ledger.sqlite','probe_plan.json'})
    safe_names.update({'coach_carry_receipt.json','executor_catalog_resolution.json','solver_lock.json','historical_ledger_rows_unchanged.json','ledger_policy_migration.json','ledger_carry_receipt.json','stage_program_summary.private.json','s0_calibration_swe.private.json','s0_calibration_imo.private.json','smoke_round_summary.private.json','smoke_abc_dryrun.private.json','micro_selection.private.json','episode_telemetry.private.json','task_image_cache_receipts.json','actual_role_lifetimes.private.json','smoke_g.diff','smoke_g.export.json'})
    if plan.get('stage') in ('2B-2','2B-3'):safe_names.discard('actor_result.json')
    safe_names.update({'task_image_preflight.json','task_image_preflight_container_commands.json','trusted_runtime_tmp_permissions.json'})
    safe_names.update({'engine_reaping_preflight.json','engine_reaping_stress_progress.json','launch_failure_metadata.json'})
    safe_names.add('approved_budget_preflight.json')
    safe_names.update({'history_storage_receipts.jsonl','history_storage_summary.json','history_storage_failures.json'})
    with tarfile.open(target,'r|gz') as tar:
        for m in tar:
            parts=Path(m.name).parts
            assert parts[0]=='output' and '..' not in parts and m.name not in seen
            if m.name=='output/ARCHIVE_SHA256.json':declared=json.load(tar.extractfile(m));continue
            assert m.isfile() or m.issym()
            if m.issym():
                data=m.linkname.encode();record={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink','target':m.linkname}
            else:
                f=tar.extractfile(m);h=hashlib.sha256();count=0;chunks=[];keep=m.name.startswith('output/task-image-diagnostics/') and m.name.endswith('.json') or (plan.get('stage')=='2B-3' and m.name.startswith('output/real-job/candidate-h1/') and m.name.endswith('.py')) or (m.name.startswith('output/cases/') and m.name.endswith('.log') and m.size<=2000000) or m.name.split('/')[-1] in safe_names or plan.get('stage') not in ('2B-2','2B-3') and m.name.startswith('output/provider-responses/') and m.name.endswith('.json') or m.name.startswith('output/wisdom/') and m.name.endswith(('.json','prompt.md','search.md','verse_mh.yaml')) and '/teacher_ws/' not in m.name
                inspect_failure=plan.get('stage') in ('2B-2','2B-3') and m.name.endswith('/actor_result.json') and m.size<=512000
                while chunk:=f.read(1024**2):h.update(chunk);count+=len(chunk);chunks.append(chunk) if keep or inspect_failure else None
                record={'sha256':h.hexdigest(),'bytes':count,'type':'file'}
                if keep:selected[m.name]=b''.join(chunks)
                elif inspect_failure:
                    raw=b''.join(chunks)
                    # This exact top-level line is produced by the pinned
                    # actor exception branch, before a loop result is merged.
                    # Successful benchmark transcripts are never JSON-decoded
                    # or written on Mac by this metadata extraction.
                    if re.search(rb'\n  "status": "stopped"[,\n]',raw):
                        failure=json.loads(raw)
                        if set(failure)<={'identity','status','error_type','broker_HTTP_status'}:
                            failed_actors.append({'source_member':m.name,'source_member_sha256':record['sha256'],'role':failure.get('identity',{}).get('role'),
                                'status':failure['status'],'error_type':failure.get('error_type'),'local_role_broker_HTTP_status':failure.get('broker_HTTP_status')})
            seen[m.name]=record
    assert declared is not None and seen==declared and len(seen)==status['artifact']['members']
    (r/'actor_failure_metadata.json').write_text(json.dumps({'scope':'exception-branch actor metadata only; no benchmark transcript parsed or retained',
        'worker_archive_sha256':sha.hexdigest(),'full_CLI_and_all_member_SHA_verified':True,'failures':failed_actors,'model_calls':0},indent=2)+'\n')
    (r/'verified_archive_member_sha256.json').write_text(json.dumps(seen,sort_keys=True,indent=2)+'\n')
    meta=r/'verified_metadata';meta.mkdir(exist_ok=True)
    for name,data in selected.items():
        path=meta/Path(name).relative_to('output');path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(data)
    receipt={'object_key':plan['results_key'],'sha256':sha.hexdigest(),'bytes':target.stat().st_size,'members':len(seen),'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True,'oss_cli_checkpoint_directory_isolated':True,'verified_unix':time.time(),'readback_deleted':True,'retained_metadata_files':list(selected)}
    target.unlink();(r/'cli_verified_receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps({k:receipt[k] for k in ['sha256','bytes','members','oss_cli_full_readback_verified','all_member_sha256_verified','readback_deleted']}))

if __name__=='__main__':main()
