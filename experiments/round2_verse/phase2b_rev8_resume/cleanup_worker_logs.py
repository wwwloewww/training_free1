"""Remove exact new worker intermediate copies after full OSS/member verification."""
from pathlib import Path
import argparse
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--apply',action='store_true');args=parser.parse_args();selected=[]
    for run in sorted(WORK.glob('verse-phase2b-rev8-resume-*')):
        proof=run/'cli_verified_receipt.json';index=run/'verified_archive_member_sha256.json';meta=run/'verified_metadata'
        if not proof.is_file() or not index.is_file() or not meta.is_dir():continue
        receipt=json.loads(proof.read_text());members=json.loads(index.read_text())
        if not receipt['oss_cli_full_readback_verified'] or not receipt['all_member_sha256_verified'] or not receipt['readback_deleted']:
            raise PermissionError('Incomplete worker archive verification')
        if not json.loads((run/'latest-status.json').read_text()).get('terminal'):raise PermissionError('Worker active')
        for path in sorted(meta.rglob('*')):
            if not path.is_file():continue
            if path.is_symlink():raise PermissionError('Symlink log cleanup refused')
            member='output/'+str(path.relative_to(meta));data=path.read_bytes()
            if members.get(member)!={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'type':'file'}:
                raise PermissionError('Local log bytes differ from fully verified archive member')
            selected.append({'local_path':str(path.relative_to(WORK)),'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
                             'source_archive_sha256':receipt['sha256'],'source_member':member})
    result={'scope':'All new Phase2B verified_metadata intermediate copies; public results and CLI receipts retained','files':selected,'bytes':sum(r['bytes'] for r in selected),
            'historical_files_touched':False,'applied':False,'created_unix':time.time()}
    if args.apply:
        target=WORK/('worker-log-cleanup-'+str(time.time_ns())+'.json');target.write_text(json.dumps(result,indent=2)+'\n')
        for row in selected:
            path=WORK/row['local_path']
            if not path.resolve().is_relative_to(WORK) or path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:
                raise PermissionError('Cleanup scope or identity changed')
            path.unlink()
        result.update(applied=True,all_planned_paths_removed=all(not (WORK/r['local_path']).exists() for r in selected))
        target.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('scope','bytes','applied','historical_files_touched')}))


if __name__=='__main__':main()
