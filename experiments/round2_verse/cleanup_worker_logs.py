"""Delete only generated log copies mapped to fully CLI-verified worker archives.

No historical stage, code, source input, credential or ongoing run is eligible.
Compact JSON results/recovery receipts stay available for final aggregation.
"""
from pathlib import Path
import argparse
import hashlib
import json
import time

ROOT=Path(__file__).resolve().parents[2];WORK=ROOT/'work/round2_verse/phase2a'


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--apply',action='store_true');args=ap.parse_args();plan=[]
    for run in sorted(WORK.glob('verse-phase2a-*')):
        proof_path=run/'cli_verified_receipt.json';meta=run/'verified_metadata'
        if not proof_path.exists() or not meta.is_dir():continue
        proof=json.loads(proof_path.read_text())
        assert proof['oss_cli_full_readback_verified'] and proof['all_member_sha256_verified'] and proof['readback_deleted']
        assert json.loads((run/'latest-status.json').read_text()).get('terminal')
        members=set(proof['retained_metadata_files'])
        for path in sorted(meta.rglob('*')):
            if not path.name.endswith(('.log','.stdout.txt','.stderr.txt')) or not path.is_file():continue
            assert not path.is_symlink()
            member='output/'+str(path.relative_to(meta));assert member in members
            data=path.read_bytes();plan.append({'path':str(path.relative_to(WORK)),'source_run_id':run.name,'source_archive_sha256':proof['sha256'],'source_archive_member':member,'local_sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)})
    record={'scope':'new Phase2A generated verified_metadata logs only','historical_files_touched':False,'worker_archives_full_CLI_and_all_members_verified':True,'files':plan,'bytes':sum(x['bytes'] for x in plan),'applied':False,'created_unix':time.time()}
    if args.apply:
        target=WORK/('worker-log-cleanup-'+str(time.time_ns())+'.json');target.write_text(json.dumps(record,indent=2)+'\n')
        for item in plan:
            path=WORK/item['path'];assert path.is_relative_to(WORK) and not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest()==item['local_sha256']
            path.unlink()
        record['applied']=True;record['all_planned_paths_removed']=all(not (WORK/x['path']).exists() for x in plan);assert record['all_planned_paths_removed']
        target.write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps({'eligible_files':len(plan),'bytes':record['bytes'],'applied':record['applied'],'historical_files_touched':False}))


if __name__=='__main__':main()
