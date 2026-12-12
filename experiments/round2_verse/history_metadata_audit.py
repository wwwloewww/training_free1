"""Read-only object metadata and sealed Git byte audit; no archive extraction."""
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import time
from infra.oss import BUCKET,PREFIX


def main():
    root=Path('work/round2_verse/phase2a');before=root/'historical_oss_before.txt';after=root/'historical_oss_current.txt'
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cp=subprocess.run(['/usr/local/bin/ossutil','ls','oss://'+BUCKET+'/'+PREFIX],env=env,capture_output=True,text=True,timeout=240)
    assert cp.returncode==0,'Object listing failed; no originals modified'
    after.write_text(cp.stdout)
    def parse(text):
        out={}
        for line in text.splitlines():
            if not re.match(r'^\d{4}-\d{2}-\d{2}\s',line):continue
            parts=line.split();assert len(parts)==8
            out[parts[-1]]=parts[:-1]
        return out
    old,new=parse(before.read_text()),parse(after.read_text());assert len(old)==12509
    missing=set(old)-set(new);changed=[key for key,value in old.items() if new.get(key)!=value]
    assert not missing and not changed,'Historical metadata changed; do not repair or overwrite original objects'
    added=set(new)-set(old);assert all(key.startswith('oss://'+BUCKET+'/'+PREFIX+'round2_verse/phase2a/') for key in added),'Unexpected new object outside Phase2A prefix'
    files=json.loads((root/'historical_git_sha256.json').read_text());baseline='e7a1f8872f08aedd48e7584c666f1e04051fa947'
    for name,expected in files.items():
        data=Path(name).read_bytes()
        if name=='LOG.md':
            original=subprocess.check_output(['git','show',baseline+':LOG.md']);assert hashlib.sha256(original).hexdigest()==expected and data.startswith(original),'LOG historical prefix changed'
        else:assert hashlib.sha256(data).hexdigest()==expected,'Historical Git bytes changed: '+name
    def canonical(mapping):return hashlib.sha256(json.dumps(mapping,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    result={'baseline_commit':baseline,'historical_object_count':len(old),'all_old_object_last_modified_size_storage_class_etag_unchanged':True,'old_object_metadata_sha256':canonical(old),'current_old_object_metadata_sha256':canonical({k:new[k] for k in old}),'historical_git_file_count':len(files),'all_old_git_bytes_unchanged_except_append_only_log':True,'new_objects_only_in_phase2a_prefix':True,'new_object_count':len(added),'checked_unix':time.time(),'model_api_calls':0,'api_tokens':0}
    (root/'historical_metadata_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))

if __name__=='__main__':main()
