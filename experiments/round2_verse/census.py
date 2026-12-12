"""Nebula-only public task artifact census. Never import any model client."""
from pathlib import Path
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
import hashlib
import time

ROOT=Path.cwd();OUT=ROOT/'output'

def fetch(url):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url,timeout=90) as response:return response.read()

def run():
    assert sys.platform=='linux'
    OUT.mkdir(exist_ok=True);records=[]
    for name,url in [('tb1','https://github.com/harbor-framework/terminal-bench-1.git'),('tblite','https://github.com/open-thoughts/OpenThoughts-TBLite.git')]:
        target=OUT/name
        cp=subprocess.run(['git','clone','--depth','1',url,str(target)],capture_output=True,text=True,timeout=600)
        record={'name':name,'repository':url,'exit_code':cp.returncode}
        if cp.returncode==0:
            record['commit']=subprocess.check_output(['git','-C',str(target),'rev-parse','HEAD']).decode().strip()
            record['source_files']=sum(p.is_file() for p in target.rglob('*') if '.git' not in p.parts)
        else:record['error_tail']=cp.stderr[-500:]
        records.append(record)
    (OUT/'public_task_sources.json').write_text(json.dumps(records,indent=2)+'\n')
    # Revision and schema discovery are retained. No missing task is silently substituted.
    metadata={}
    for repo in ['nebius/SWE-rebench','nebius/SWE-rebench-leaderboard']:
        try:
            data=fetch('https://huggingface.co/api/datasets/'+repo);value=json.loads(data)
            metadata[repo]={'sha':value.get('sha'),'siblings':[x['rfilename'] for x in value.get('siblings',[])]}
        except Exception as e:metadata[repo]={'error_type':type(e).__name__,'error':str(e)[:300]}
    (OUT/'swe_metadata.json').write_text(json.dumps(metadata,indent=2)+'\n')
    for domain in ('swe','tb'):
        for role in ('train','val'):
            filename={'swe':{'train':'swe_train_v6.json','val':'swe_val_v6.json'},'tb':{'train':'tb_train_v3.json','val':'tb_val_v4.json'}}[domain][role]
            m=json.loads((ROOT/'upstream/data/splits'/filename).read_text())
            if domain=='tb':
                rows=[]
                for iid in m['instance_ids']:
                    candidates=[]
                    for source,folder in [('tb1',OUT/'tb1/original-tasks'),('tblite',OUT/'tblite')]:
                        task=folder/iid
                        if task.is_dir():
                            files=[p for p in task.rglob('*') if p.is_file() and '.git' not in p.parts]
                            sha=hashlib.sha256()
                            for p in sorted(files):sha.update(str(p.relative_to(task)).encode()+b'\0'+p.read_bytes()+b'\0')
                            candidates.append({'source':source,'relative_directory':str(task.relative_to(OUT)),'full_task_tree_sha256':sha.hexdigest(),'files':len(files),'compose':any((task/p).exists() for p in ['docker-compose.yaml','docker-compose.yml','environment/docker-compose.yaml']),'dockerfile':any((task/p).exists() for p in ['Dockerfile','environment/Dockerfile']),'test_runner':[(task/p).exists() for p in ['run-tests.sh','tests/test.sh']]})
                    rows.append({'instance_id':iid,'candidates':candidates})
                (OUT/(domain+'_'+role+'_artifact_census.json')).write_text(json.dumps(rows,indent=2)+'\n')
    return {'public_sources':records,'swe_metadata_repositories':list(metadata),'api_calls':0,'tokens':0,'evolution_started':False}

if __name__=='__main__':
    print(json.dumps(run()),flush=True)
