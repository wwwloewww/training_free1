"""Exact cleanup map from a fully CLI/member-verified Phase2B delivery."""
from pathlib import Path
import argparse
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[3];WORK=ROOT/'work/round2_verse/phase2b_rev8_resume'
PUBLIC=ROOT/'results/round2_verse/phase2b_rev8_resume'


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--archive-id',required=True);parser.add_argument('--apply',action='store_true');args=parser.parse_args()
    folder=WORK/args.archive_id
    if not args.archive_id.startswith('delivery-') or folder.parent!=WORK or folder.is_symlink():raise PermissionError('New scoped delivery only')
    receipt=json.loads((PUBLIC/'delivery_archive.json').read_text())
    if not receipt['object_suffix'].endswith('/'+args.archive_id+'/evidence.tar.gz') or not all(receipt[k] for k in ('oss_cli_full_readback_verified','all_member_sha256_verified','local_archive_deleted')):
        raise PermissionError('Delivery full verification required')
    members=json.loads((folder/'verified_members.json').read_text());raw=(folder/'local_log_copies.json').read_bytes()
    if members['metadata/local_log_copies.json']!={'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)}:
        raise PermissionError('Cleanup map does not match verified archive')
    selected=[]
    for row in json.loads(raw):
        relative=Path(row['local_path']);path=WORK/relative
        if relative.is_absolute() or '..' in relative.parts or not relative.parts or not (relative.parts[0].startswith('verse-phase2b-rev8-resume-') or relative.parts[0]=='public-input-cache'):
            raise PermissionError('Historical or unrelated path is never eligible')
        if any(p.is_symlink() for p in [path,*path.parents] if p.is_relative_to(WORK)):raise PermissionError('Symlink cleanup refused')
        if members[row['archive_member']]['sha256']!=row['archived_sha256']:raise PermissionError('Archived log identity mismatch')
        if not path.exists():continue
        data=path.read_bytes()
        if len(data)!=row['original_bytes'] or hashlib.sha256(data).hexdigest()!=row['original_sha256']:raise PermissionError('Local log changed after archive')
        selected.append(row)
    result={'scope':'new Phase2B coordinator/public-cache logs only','files':selected,'bytes':sum(r['original_bytes'] for r in selected),
            'historical_files_touched':False,'source_archive_sha256':receipt['sha256'],'applied':False}
    if args.apply:
        target=WORK/('delivery-log-cleanup-'+str(time.time_ns())+'.json');target.write_text(json.dumps(result,indent=2)+'\n')
        for row in selected:
            path=WORK/row['local_path']
            if hashlib.sha256(path.read_bytes()).hexdigest()!=row['original_sha256']:raise PermissionError('Concurrent log modification')
            path.unlink()
        result.update(applied=True,all_planned_paths_removed=all(not (WORK/r['local_path']).exists() for r in selected))
        target.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:result[k] for k in ('scope','bytes','applied','historical_files_touched')}))


if __name__=='__main__':main()
