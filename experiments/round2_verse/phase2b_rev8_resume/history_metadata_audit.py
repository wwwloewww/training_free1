"""Phase2B-only bookkeeping; never overwrite a Phase2A or earlier receipt."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT/'work/round2_verse/phase2b_rev8_resume'


def parse(text):
    rows = {}
    for line in text.splitlines():
        if not re.match(r'^\d{4}-\d{2}-\d{2}\s', line):continue
        parts = line.split()
        assert len(parts) == 8 and parts[-1] not in rows
        rows[parts[-1]] = parts[:-1]
    return rows


def canonical(rows):
    return hashlib.sha256(json.dumps(rows, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--snapshot',action='store_true');args=ap.parse_args()
    storage=json.loads((ROOT/'.local/storage.json').read_text());bucket=storage['bucket'];prefix=storage['project_prefix']
    assert prefix.endswith('/')
    WORK.mkdir(parents=True,exist_ok=True)
    before=WORK/'historical_oss_before.txt'
    if args.snapshot:assert not before.exists(),'Never replace a historical snapshot'
    else:assert before.exists(),'Historical snapshot required'
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','ls','oss://'+bucket+'/'+prefix],env=env,capture_output=True,text=True,timeout=300)
    assert cp.returncode==0,'Read-only historical object listing failed'
    current=parse(cp.stdout);assert current
    if args.snapshot:
        assert not any(k.startswith('oss://'+bucket+'/'+prefix+'round2_verse/phase2b_rev8_resume/') for k in current),'First Phase2B write preceded snapshot'
        before.write_text(cp.stdout)
        record={'schema':'phase2b_rev8_resume-history-before/v1','baseline':'eeab775c88f4d69906ea7058554dd1712c4886eb','objects':len(current),'canonical_metadata_sha256':canonical(current),'checked_unix':time.time()}
        (WORK/'historical_snapshot.json').write_text(json.dumps(record,indent=2)+'\n')
        print(json.dumps(record));return
    old=parse(before.read_text());changed=[key for key,value in old.items() if current.get(key)!=value]
    assert not changed,'Historical metadata changed; do not overwrite or repair originals'
    added=set(current)-set(old)
    assert all(k.startswith('oss://'+bucket+'/'+prefix+'round2_verse/phase2b_rev8_resume/') for k in added),'Unexpected write outside Phase2B'
    baseline='eeab775c88f4d69906ea7058554dd1712c4886eb';files=json.loads((WORK/'historical_git_sha256.json').read_text())
    for name,expected in files.items():
        data=(ROOT/name).read_bytes()
        if name=='LOG.md':
            original=subprocess.check_output(['git','show',baseline+':LOG.md'],cwd=ROOT)
            assert data.startswith(original) and hashlib.sha256(original).hexdigest()==expected
        else:assert hashlib.sha256(data).hexdigest()==expected,name
    (WORK/'historical_oss_current.txt').write_text(cp.stdout)
    result={'historical_object_count':len(old),'old_object_metadata_sha256':canonical(old),'current_old_object_metadata_sha256':canonical({k:current[k] for k in old}),
            'all_old_object_metadata_unchanged':True,'historical_Git_file_count':len(files),'all_old_Git_bytes_unchanged_except_append_LOG':True,
            'new_objects_only_in_phase2b_rev8_resume':True,'new_object_count':len(added),'checked_unix':time.time(),'model_api_calls':0,'api_tokens':0}
    (WORK/'historical_metadata_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
