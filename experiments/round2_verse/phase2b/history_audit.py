"""Opaque full-body OSS CLI SHA audit, streamed to RAM without local payloads.

Every expected SHA comes from a pre-Phase2B receipt. Neither archive members nor
sealed task data are extracted or interpreted. No Phase2A receipt is modified.
"""
from pathlib import Path
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import threading
import time

ROOT=Path(__file__).resolve().parents[3]
WORK=ROOT/'work/round2_verse/phase2b'
OLD=ROOT/'work/round2_verse/phase2a'


def build_plan():
    target=WORK/'historical_archive_plan.json'
    assert not target.exists(),'Never replace a historical SHA plan'
    storage=json.loads((ROOT/'.local/storage.json').read_text());bucket=storage['bucket'];prefix=storage['project_prefix'];objects={}
    def add(key,sha,size,source):
        assert key.startswith(prefix) and not key.startswith(prefix+'round2_verse/phase2b/')
        assert re.fullmatch('[0-9a-f]{64}',sha) and type(size) is int and size>0
        if key in objects:assert objects[key]['expected_sha256']==sha and objects[key]['bytes']==size
        else:objects[key]={'key':key,'expected_sha256':sha,'bytes':size,'prior_receipt':source}
    old=json.loads((OLD/'historical_archive_plan.json').read_text())
    assert len(old['objects'])==577
    for row in old['objects']:add(row['key'],row['expected_sha256'],row['bytes'],'phase2a/historical_archive_plan.json')
    for run in sorted(OLD.glob('verse-phase2a-*')):
        proof=run/'cli_verified_receipt.json'
        if proof.exists():
            r=json.loads(proof.read_text());assert r['oss_cli_full_readback_verified'] and r['all_member_sha256_verified'];add(r['object_key'],r['sha256'],r['bytes'],str(proof.relative_to(OLD)))
        for proof in (run/'case-cli-receipts').glob('*.json'):
            r=json.loads(proof.read_text());assert r['oss_cli_full_readback_verified'] and r['all_member_sha256_verified'];add(prefix+r['object_suffix'],r['sha256'],r['bytes'],str(proof.relative_to(OLD)))
        image_files=[p for p in run.glob('image-cli-*.json') if re.fullmatch(r'image-cli-(?:failed-)?[0-9a-f]{24}\.json',p.name)]
        if image_files:
            private=json.loads((run/'bundle/private-offline.json').read_text())
            for proof in image_files:
                r=json.loads(proof.read_text())
                if not r.get('oss_cli_full_readback_verified'):continue
                case=re.search('[0-9a-f]{24}',proof.stem).group(0);cap=private['image_capabilities'][case]
                add(prefix+cap['image_suffix'],r['outer_sha256'],r['bytes'],str(proof.relative_to(OLD)))
    for parent in ('public-image-cache','public-input-cache'):
        for proof in (OLD/parent).glob('*/producer_receipt.json'):
            p=json.loads(proof.read_text());cli=proof.with_name('cli_verified_receipt.json')
            if not cli.exists():continue
            r=json.loads(cli.read_text());assert r['oss_cli_full_readback_verified'] and r['outer_sha256']==p['sha256']
            add(p['key'],p['sha256'],p['bytes'],str(proof.relative_to(OLD)))
    proof=ROOT/'results/round2_verse/phase2a_preflight/delivery_archive.json';r=json.loads(proof.read_text());assert r['oss_cli_full_readback_verified'] and r['all_member_sha256_verified']
    add(prefix+r['object_suffix'],r['sha256'],r['bytes'],'phase2a_preflight/delivery_archive.json')
    before=(WORK/'historical_oss_before.txt').read_text();old_keys={line.split()[-1].removeprefix('oss://'+bucket+'/') for line in before.splitlines() if re.match(r'^\d{4}-\d{2}-\d{2}\s',line)}
    assert set(objects)<=old_keys,'Previously verified historical object missing'
    unknown=sorted(key for key in old_keys if key.endswith(('.tar.gz','.tgz','.oci.tar','.archive.tar')) and key not in objects)
    record={'bucket':bucket,'objects':list(objects.values()),'archive_members_extracted':False,'local_payload_bytes_saved':0,'unresolved_historical_archive_keys':unknown}
    target.write_text(json.dumps(record,indent=2)+'\n');print(json.dumps({'historical_objects_with_prior_SHA':len(objects),'bytes':sum(x['bytes'] for x in objects.values()),'unresolved_archives':len(unknown)}))


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--build-plan',action='store_true');ap.add_argument('--workers',type=int,default=6);ap.add_argument('--object-wall-limit',type=int,default=7200);args=ap.parse_args()
    if not 1<=args.workers<=24:raise ValueError('Bounded OSS read concurrency required')
    if not 600<=args.object_wall_limit<=14400:raise ValueError('Bounded per-object storage read deadline required')
    if args.build_plan:build_plan();return
    plan=json.loads((WORK/'historical_archive_plan.json').read_text());assert not plan['unresolved_historical_archive_keys'],'Resolve every prior archive identity before auditing'
    receipts=WORK/'historical_archive_cli_receipts.jsonl';known={}
    if receipts.exists():
        for line in receipts.read_text().splitlines():
            row=json.loads(line);known[row['key']]=row
    for item in plan['objects']:
        if item['key'] in known:assert known[item['key']]['sha256']==item['expected_sha256'] and known[item['key']]['bytes']==item['bytes']
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    def verify(row):
        process=subprocess.Popen(['/usr/local/bin/ossutil','cat','oss://'+plan['bucket']+'/'+row['key'],'--connect-timeout','15','--read-timeout','120'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        timer=threading.Timer(max(600,min(args.object_wall_limit,int(row['bytes']/1024**2*12)+300)),process.kill);timer.start()
        try:
            digest=hashlib.sha256();remaining=row['bytes']
            while remaining:
                chunk=process.stdout.read(min(4*1024**2,remaining))
                if not chunk:raise RuntimeError('Short historical object body')
                digest.update(chunk);remaining-=len(chunk)
            footer=process.stdout.read(2048)
            assert not footer or re.fullmatch(rb'\s*[0-9.]+\(s\) elapsed\s*',footer),'Unexpected CLI footer'
            assert process.wait(timeout=30)==0 and digest.hexdigest()==row['expected_sha256'],'Prior SHA mismatch or CLI failure; do not repair originals'
            return {'key':row['key'],'sha256':digest.hexdigest(),'bytes':row['bytes'],'prior_sha_matches':True,'oss_cli_full_readback_verified':True,'archive_members_not_extracted':True,'local_payload_bytes_saved':0,'verified_unix':time.time()}
        finally:
            timer.cancel()
            if process.poll() is None:process.kill();process.wait()
            process.stdout.close();process.stderr.close()
    todo=[x for x in plan['objects'] if x['key'] not in known];failures=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures={pool.submit(verify,row):row['key'] for row in todo}
        for future in concurrent.futures.as_completed(futures):
            try:row=future.result()
            except Exception as error:failures.append({'key':futures[future],'error_type':type(error).__name__});continue
            known[row['key']]=row
            with receipts.open('a') as handle:handle.write(json.dumps(row)+'\n');handle.flush();os.fsync(handle.fileno())
            if len(known)%50==0:print(json.dumps({'historical_archives_verified':len(known),'total':len(plan['objects'])}),flush=True)
    if failures:
        (WORK/('historical_read_failures-'+str(time.time_ns())+'.json')).write_text(json.dumps(failures,indent=2)+'\n')
        raise RuntimeError('Historical full reads incomplete; preserve receipts and retry only storage reads')
    assert len(known)==len(plan['objects'])
    result={'historical_archive_count':len(known),'whole_archive_bytes':sum(x['bytes'] for x in known.values()),'all_prior_sha256_match':True,'all_full_oss_cli_readbacks_verified':True,'archive_members_not_extracted':True,'local_payload_bytes_saved':0,'receipt_file_sha256':hashlib.sha256(receipts.read_bytes()).hexdigest(),'completed_unix':time.time()}
    (WORK/'historical_archive_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)


if __name__=='__main__':main()
