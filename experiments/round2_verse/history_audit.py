"""Storage-only SHA audit; never extract archives, import actors or call models."""
from pathlib import Path
import concurrent.futures
import hashlib
import json
import os
import subprocess
import time


def main():
    root=Path('work/round2_verse/phase2a');plan=json.loads((root/'historical_archive_plan.json').read_text())
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    readback=root/'history-readback';readback.mkdir(exist_ok=True)
    receipts=root/'historical_archive_cli_receipts.jsonl';known={}
    if receipts.exists():
        for line in receipts.read_text().splitlines():
            x=json.loads(line);known[x['key']]=x
    def verify(pair):
        i,row=pair;target=readback/('%04d.partial'%i)
        q=subprocess.run(['/usr/local/bin/ossutil','cp','oss://'+plan['bucket']+'/'+row['key'],str(target),'-f','--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=max(360,min(1200,int(row['bytes']/1024**2*4)+180)))
        if q.returncode:raise RuntimeError('OSS CLI readback failed at index '+str(i))
        h=hashlib.sha256()
        with target.open('rb') as f:
            while chunk:=f.read(4*1024**2):h.update(chunk)
        actual=h.hexdigest();size=target.stat().st_size
        assert size==row['bytes'] and actual==row['expected_sha256'],'Historical SHA mismatch; do not alter original object'
        target.unlink()
        Path(str(target)+'.temp').unlink(missing_ok=True)
        return {'key':row['key'],'sha256':actual,'bytes':size,'prior_sha_matches':True,'oss_cli_full_readback_verified':True,'local_copy_deleted':True,'verified_unix':time.time()}
    todo=[(i,x) for i,x in enumerate(plan['objects']) if x['key'] not in known]
    failures=[]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures={pool.submit(verify,x):x[0] for x in todo}
        for future in concurrent.futures.as_completed(futures):
            try:row=future.result()
            except Exception as error:
                failures.append({'index':futures[future],'error_type':type(error).__name__,'message':str(error)[:150]})
                continue
            known[row['key']]=row
            with receipts.open('a') as f:f.write(json.dumps(row)+'\n');f.flush();os.fsync(f.fileno())
            if len(known)%50==0:print(json.dumps({'archives_verified':len(known),'total':len(plan['objects'])}),flush=True)
    if failures:
        (root/'historical_read_failures.json').write_text(json.dumps(failures,indent=2)+'\n')
        raise RuntimeError('Bounded OSS reads incomplete: '+str(len(failures))+'; successful receipts retained')
    assert len(known)==len(plan['objects'])==577
    result={'historical_archive_count':len(known),'whole_archive_bytes':sum(x['bytes'] for x in known.values()),'all_prior_sha256_match':True,'all_full_oss_cli_readbacks_verified':True,'archive_members_not_extracted':True,'local_temporary_copies_deleted':not any(readback.iterdir()),'receipt_file_sha256':hashlib.sha256(receipts.read_bytes()).hexdigest(),'completed_unix':time.time()}
    (root/'historical_archive_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)

if __name__=='__main__':main()
