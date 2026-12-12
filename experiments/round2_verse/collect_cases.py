"""Full OSS CLI/member verification of completed per-case emergency archives.

Storage bookkeeping only. No extraction or execution of task/reference files.
Each verified temporary archive is deleted; only small hashes/results remain.
"""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import tarfile
import time


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run-dir',type=Path,required=True);args=ap.parse_args();r=args.run_dir
    plan=json.loads((r/'plan.json').read_text())
    assert plan['case_index_key']==plan['prefix']+'case-index.json'
    env={k:v for k,v in os.environ.items() if k.upper() not in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY')}
    cli=['/usr/local/bin/ossutil'];uri='oss://'+plan['bucket']+'/'
    cp=subprocess.run(cli+['cat',uri+plan['case_index_key'],'--connect-timeout','15','--read-timeout','60'],env=env,capture_output=True,text=True,timeout=90)
    assert cp.returncode==0,'Case index not available'
    index,_=json.JSONDecoder().raw_decode(cp.stdout.lstrip());assert index['model_api_calls']==index['api_tokens']==0
    assert len({x['case_id'] for x in index['artifacts']})==len(index['artifacts'])
    base=plan['prefix'].split('round2_verse/phase2a/',1)[0];receipts=r/'case-cli-receipts';receipts.mkdir(exist_ok=True)
    for item in index['artifacts']:
        case_id=item['case_id'];assert len(case_id)==24 and all(c in '0123456789abcdef' for c in case_id)
        key=base+item['object_suffix'];assert key==plan['prefix']+'cases/'+case_id+'/evidence.tar.gz'
        proof=receipts/(case_id+'.json')
        if proof.exists():
            old=json.loads(proof.read_text());assert old['sha256']==item['sha256'] and old['all_member_sha256_verified'] and old['local_archive_deleted'];continue
        temporary=r/(case_id+'.readback.tar.gz')
        checkpoint=r/'cli-checkpoints'/('case-'+case_id+'-'+str(time.time_ns()));checkpoint.parent.mkdir(exist_ok=True)
        cp=subprocess.run(cli+['cp',uri+key,str(temporary),'-f','--checkpoint-dir',str(checkpoint.resolve()),'--retry-times','2','--connect-timeout','15','--read-timeout','120'],env=env,capture_output=True,timeout=360)
        assert cp.returncode==0,'Private OSS transfer error suppressed'
        h=hashlib.sha256()
        with temporary.open('rb') as handle:
            while chunk:=handle.read(1024**2):h.update(chunk)
        assert temporary.stat().st_size==item['bytes'] and h.hexdigest()==item['sha256']
        seen={};declared=None;selected={}
        with tarfile.open(temporary,'r|gz') as archive:
            for member in archive:
                path=Path(member.name);assert path.parts[0]=='case' and '..' not in path.parts and member.name not in seen
                if member.name=='case/ARCHIVE_SHA256.json':declared=json.load(archive.extractfile(member));continue
                assert member.isfile() or member.issym()
                if member.issym():
                    data=member.linkname.encode();record={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'symlink','target':member.linkname}
                else:
                    source=archive.extractfile(member);digest=hashlib.sha256();size=0;chunks=[]
                    keep=path.name in ('qualification.json','grader_cache_recipe.json','image_cache_request.json','image_cli_receipt.json','case_result.json')
                    assert not keep or member.size<2*1024**2
                    while chunk:=source.read(1024**2):digest.update(chunk);size+=len(chunk);chunks.append(chunk) if keep else None
                    record={'sha256':digest.hexdigest(),'bytes':size,'type':'file'}
                    if keep:selected[str(path.relative_to('case'))]=b''.join(chunks)
                seen[member.name]=record
        assert declared==seen and len(seen)==item['members']
        row=json.loads(selected['qualification.json']);assert row['case_id']==case_id and row.get('source_sha256')==item.get('source_sha256') and row['model_api_calls']==row['api_tokens']==0
        for name,data in selected.items():
            destination=r/'verified_case_metadata'/case_id/name;destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(data)
        temporary.unlink()
        proof.write_text(json.dumps({**item,'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True,'oss_cli_checkpoint_directory_isolated':True,'local_archive_deleted':True,'verified_unix':time.time()},indent=2)+'\n')
    (r/'verified-case-index.json').write_text(json.dumps(index,indent=2)+'\n')
    print(json.dumps({'per_case_archives_verified':len(index['artifacts']),'temporary_archives_deleted':True,'model_api_calls':0,'api_tokens':0}))


if __name__=='__main__':main()
