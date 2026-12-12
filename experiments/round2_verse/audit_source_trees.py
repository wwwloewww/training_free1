"""Public Git commit/tree metadata audit, with no checkout or task execution.

GitHub's unauthenticated API may be rate limited. A shallow blobless bare clone
reads the original Git tree instead; only symlink-target blobs, if any, are read.
"""
from pathlib import Path
import concurrent.futures
import hashlib
import json
import os
import posixpath
import subprocess

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'work/round2_verse/phase2a'


def main():
    sources=json.loads((WORK/'verse-phase2a-assets-20261211-v3/verified_metadata/census/public_task_sources.json').read_text())
    env={**os.environ,'GIT_TERMINAL_PROMPT':'0'}
    def check(source):
        assert source['repository'] in ['https://github.com/harbor-framework/terminal-bench-1.git','https://github.com/open-thoughts/OpenThoughts-TBLite.git']
        folder=WORK/'public-git-metadata'/source['name'];folder.parent.mkdir(exist_ok=True)
        def git(*args):return subprocess.check_output(['git','-c','credential.helper=','-C',str(folder),*args],env=env,stderr=subprocess.PIPE,timeout=180)
        if not folder.exists():
            cp=subprocess.run(['git','-c','credential.helper=','clone','--bare','--filter=blob:none','--depth=1',source['repository'],str(folder)],env=env,capture_output=True,timeout=300)
            assert cp.returncode==0,'Public Git metadata clone failed'
        probe=subprocess.run(['git','-C',str(folder),'cat-file','-e',source['commit']+'^{commit}'],env=env,capture_output=True)
        if probe.returncode:git('fetch','--filter=blob:none','--depth=1','origin',source['commit'])
        assert git('rev-parse',source['commit']+'^{commit}').decode().strip()==source['commit']
        raw=git('ls-tree','-r','-t','-z','--full-tree',source['commit']);nodes={}
        for record in raw.split(b'\0'):
            if not record:continue
            header,name=record.split(b'\t',1);mode,kind,sha=header.decode().split();nodes[name.decode()]={'mode':mode,'type':kind,'sha':sha}
        links=[]
        for name,node in nodes.items():
            if node['mode']!='120000':continue
            target=git('cat-file','-p',node['sha']).decode();resolved=posixpath.normpath(posixpath.join(posixpath.dirname(name),target))
            links.append({'path':name,'target':target,'resolved':resolved,'target_is_directory':nodes.get(resolved,{}).get('type')=='tree'})
        return {'name':source['name'],'repository':source['repository'],'commit':source['commit'],'git_tree_sha':git('rev-parse',source['commit']+'^{tree}').decode().strip(),'git_blob_count':sum(x['type']=='blob' for x in nodes.values()),'census_is_file_count':source['source_files'],'symlinks':links,'directory_symlink_count':sum(x['target_is_directory'] for x in links),'raw_ls_tree_sha256':hashlib.sha256(raw).hexdigest(),'checkout_created':False,'task_or_model_code_executed':False}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(check,sources))
    result={'sources':results,'public_Git_metadata_only':True,'model_api_calls':0,'api_tokens':0}
    (WORK/'task_source_tree_audit.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result))


if __name__=='__main__':main()
