"""Remove scoped generated log copies after the final evidence CLI readback.

Only exact paths and original hashes in the verified archive's cleanup map are
eligible. Redacted archive member hashes and the entire mapping are checked.
Historical stages, source files, credentials and compact recovery JSON stay put.
"""
from pathlib import Path
import argparse
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'work/round2_verse/phase2a'
PUBLIC=ROOT/'results/round2_verse/phase2a_preflight'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--archive-id',required=True);ap.add_argument('--apply',action='store_true');args=ap.parse_args()
    folder=WORK/args.archive_id
    assert args.archive_id.startswith('delivery-') and folder.parent==WORK and folder.is_dir() and not folder.is_symlink()
    receipt=json.loads((PUBLIC/'delivery_archive.json').read_text())
    assert receipt['object_suffix'].endswith('/'+args.archive_id+'/evidence.tar.gz')
    assert receipt['oss_cli_full_readback_verified'] and receipt['all_member_sha256_verified'] and receipt['local_archive_deleted']
    members=json.loads((folder/'verified_members.json').read_text());raw=(folder/'local_log_copies.json').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==members['metadata/local_log_copies.json']['sha256']
    assert len(raw)==members['metadata/local_log_copies.json']['bytes']
    # Refuse to clean coordinator logs while any submitted worker is active.
    for run in WORK.glob('verse-phase2a-*'):
        if not (run/'task.json').exists():continue
        status=json.loads((run/'latest-status.json').read_text())
        platform=json.loads((run/'platform-check.json').read_text()) if (run/'platform-check.json').exists() else {}
        assert status.get('terminal') or platform.get('platform_status') in ('FAILED','SUCCEEDED','CANCELLED'),run.name
    selected=[]
    for item in json.loads(raw):
        relative=Path(item['local_path']);assert not relative.is_absolute() and '..' not in relative.parts
        path=WORK/relative
        assert relative.parts[0].startswith('verse-phase2a-') or relative.parts[0] in ('public-image-cache','public-input-cache')
        assert path.name.endswith(('.log','.txt')) and not any(parent.is_symlink() for parent in [path,*path.parents] if parent.is_relative_to(WORK))
        assert members[item['archive_member']]['sha256']==item['archived_sha256']
        if not path.exists():continue
        data=path.read_bytes();assert len(data)==item['original_bytes'] and hashlib.sha256(data).hexdigest()==item['original_sha256'],str(relative)
        selected.append(item)
    record={'scope':'new Phase2A generated coordinator and public-transfer log copies only','source_archive_sha256':receipt['sha256'],'files':selected,'bytes':sum(x['original_bytes'] for x in selected),'historical_files_touched':False,'applied':False}
    if args.apply:
        target=WORK/('delivery-log-cleanup-'+str(time.time_ns())+'.json');target.write_text(json.dumps(record,indent=2)+'\n')
        for item in selected:
            path=WORK/item['local_path'];assert hashlib.sha256(path.read_bytes()).hexdigest()==item['original_sha256'];path.unlink()
        record['applied']=True;record['all_planned_paths_removed']=all(not (WORK/x['local_path']).exists() for x in selected);assert record['all_planned_paths_removed']
        target.write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({'eligible_files':len(selected),'bytes':record['bytes'],'applied':record['applied'],'historical_files_touched':False}))


if __name__=='__main__':main()
