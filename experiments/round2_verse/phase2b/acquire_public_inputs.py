"""Storage-only public SWE image acquisition for bounded full-pool preflight.

Exact input GET capabilities are prepared ahead of time. OSS receipts carry only
hashes/IDs, no credentials or signed URLs. No task/model/container code executes
on the Mac. Concurrent acquisitions use independent immutable object paths.
"""
from pathlib import Path
import argparse
import concurrent.futures
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from infra.oss import bucket,PREFIX
from experiments.round2_verse.verify_oci import verify

ROOT=Path(__file__).resolve().parents[3]


def acquire(cap,retry_failed=False):
    assert cap['image_suffix'].startswith('round2_verse/phase2b/') and cap['receipt_suffix'].startswith('round2_verse/phase2b/')
    ref=cap['reference'];name=hashlib.sha256(ref.encode()).hexdigest();folder=ROOT/'work/round2_verse/phase2b/public-input-cache'/name;folder.mkdir(parents=True,exist_ok=True)
    final=folder/'worker_receipt.json';store=bucket();store.session.session.trust_env=False;key=PREFIX+cap['image_suffix']
    if final.exists():
        proof=json.loads(final.read_text());assert proof['reference']==ref and proof['object_suffix']==cap['image_suffix']
        store.put_object(PREFIX+cap['receipt_suffix'],json.dumps(proof).encode());return proof
    expected_manifest=cap.get('expected_manifest')
    # Fence the short metadata transition, including failure preservation and
    # replacement of its old intent. Ordinary prefetch must not slip into the
    # unlink/create gap and start an unpinned request during bounded recovery.
    # flock releases automatically on host interruption; no stale gate reset.
    with (folder/'acquire-transition.lock').open('a') as gate:
        try:fcntl.flock(gate,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return {'reference':ref,'status':'acquisition_transition_busy_no_duplicate'}
        if retry_failed:
            failure=folder/'acquisition_failure.json'
            if not failure.exists():return {'reference':ref,'status':'no_failed_attempt_to_recover'}
            number=2 if (folder/'attempt-1').exists() else 1
            if (folder/'attempt-2').exists():return {'reference':ref,'status':'two_bounded_transport_recoveries_exhausted'}
            guard_path=folder/('bounded-recovery.intent.json' if number==1 else 'bounded-recovery-2.intent.json')
            try:guard=os.open(guard_path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            except FileExistsError:return {'reference':ref,'status':'bounded_recovery_already_attempted_no_duplicate'}
            with os.fdopen(guard,'w') as handle:json.dump({'started_unix':time.time(),'recovery_attempt':number,'maximum_transport_recoveries':2},handle)
            prior=folder/('attempt-'+str(number));prior.mkdir(exist_ok=False)
            for name in ['acquire.intent.json','acquisition_failure.json','transfer.log','source_identity.json','manifest.json']:
                if (folder/name).exists():shutil.copyfile(folder/name,prior/name)
            prior_key=PREFIX+cap['receipt_suffix'].rsplit('/',1)[0]+'/attempt-'+str(number)+'-failure.json';assert not store.object_exists(prior_key);store.put_object(prior_key,failure.read_bytes())
            if (prior/'source_identity.json').exists():expected_manifest=json.loads((prior/'source_identity.json').read_text())['manifest_digest']
            failure.unlink();(folder/'acquire.intent.json').unlink()
        lock=folder/'acquire.intent.json'
        try:fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        except FileExistsError:return {'reference':ref,'status':'acquisition_already_started_no_duplicate'}
        with os.fdopen(fd,'w') as handle:json.dump({'pid':os.getpid(),'started_unix':time.time(),'reference':ref},handle)
    try:
        producer=folder/'producer_receipt.json';cli=folder/'cli_verified_receipt.json'
        if not producer.exists():
            command=[sys.executable,str(ROOT/'experiments/round2_verse/phase2b/cache_public_image.py'),'--reference',ref,'--download','--target-object-suffix',cap['image_suffix']]
            if expected_manifest:command+=['--expected-manifest',expected_manifest]
            with (folder/'transfer.log').open('w') as log:cp=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,timeout=3*3600)
            if cp.returncode:raise RuntimeError('public_registry_transfer_or_verification_failed')
        source=json.loads(producer.read_text());assert source['reference']==ref and source['key']==key
        if cli.exists():receipt=json.loads(cli.read_text())
        else:
            from infra.oss import BUCKET
            receipt=verify(BUCKET,key,source['sha256'],source['bytes'],source['image_id']);cli.write_text(json.dumps(receipt,indent=2)+'\n')
        assert receipt['oss_cli_full_readback_verified'] and source['image_id'] in receipt['image_config_ids'] and receipt['outer_sha256']==source['sha256']
        proof={'reference':ref,'object_suffix':cap['image_suffix'],'sha256':source['sha256'],'bytes':source['bytes'],'image_id':source['image_id'],'manifest_digest':source['manifest_digest'],'archive_format':receipt.get('archive_format','oci-archive'),'cli_verified':True,'image_config_identity_matches':True,'all_registry_blob_sha256_verified':source['all_registry_blob_sha256_verified'],'all_image_blob_sha256_verified':receipt.get('all_image_blob_sha256_verified',receipt.get('all_oci_blob_sha256_verified',False)),'reused_prior_cli_verified_blob_bytes':source.get('reused_prior_cli_verified_blob_bytes',0),'local_image_bytes_saved':0,'model_api_calls':0,'api_tokens':0}
        assert proof['all_registry_blob_sha256_verified'] and proof['all_image_blob_sha256_verified']
        final.write_text(json.dumps(proof,indent=2)+'\n');store.put_object(PREFIX+cap['receipt_suffix'],json.dumps(proof).encode());return proof
    except Exception as error:
        # A failed acquisition is a technical preflight exclusion, never a model
        # accuracy score. Preserve the source intent and bounded local diagnostic.
        failure={'reference':ref,'object_suffix':cap['image_suffix'],'acquisition_failed':True,'reason':type(error).__name__+':'+str(error)[:150],'model_api_calls':0,'api_tokens':0}
        (folder/'acquisition_failure.json').write_text(json.dumps(failure,indent=2)+'\n')
        store.put_object(PREFIX+cap['receipt_suffix'],json.dumps(failure).encode());return failure


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);ap.add_argument('--case-id');ap.add_argument('--workers',type=int,default=2);ap.add_argument('--retry-failed',action='store_true');args=ap.parse_args();assert 1<=args.workers<=4
    private=json.loads((args.run_dir/'bundle/private-offline.json').read_text());caps=private['public_input_capabilities'];selected={}
    for case_id,cap in caps.items():
        if args.case_id and case_id!=args.case_id:continue
        if not args.case_id and (private.get('compat_domain','both')=='tb' or int(case_id,16)%private.get('compat_shards',1)!=private.get('compat_shard',0)):continue
        if not args.case_id and cap['reference'] in private.get('public_task_image_cache',{}):continue
        if args.retry_failed and not (ROOT/'work/round2_verse/phase2b/public-input-cache'/hashlib.sha256(cap['reference'].encode()).hexdigest()/'acquisition_failure.json').exists():continue
        bound=private.get('public_task_image_cache',{}).get(cap['reference'])
        selected[cap['reference']]={**cap,'expected_manifest':bound['manifest_digest']} if bound else cap
    if args.case_id:assert len(selected)==1
    print(json.dumps({'public_images_selected':len(selected),'workers':args.workers,'model_api_calls':0,'api_tokens':0,'local_image_files':0}),flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures=[pool.submit(acquire,cap,args.retry_failed) for cap in selected.values()]
        for future in concurrent.futures.as_completed(futures):
            result=future.result();print(json.dumps({k:result[k] for k in ['reference','sha256','bytes','cli_verified','acquisition_failed','reason','status'] if k in result}),flush=True)

if __name__=='__main__':main()
