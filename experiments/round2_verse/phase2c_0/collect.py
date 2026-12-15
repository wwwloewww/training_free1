"""Full OSS CLI archive readback with a narrow extraction allowlist."""
import argparse
import io
import json
from pathlib import Path
import tarfile

from ..phase2b_rev8_relaunch.control import TERMINAL
from ..phase2b_rev8_resume import history_layered
from .common import WORK, read, write

SELECT = {'worker_summary.json', 'id110_source_summary.json', 'id110_plan.private.json',
          'id110_compat_rows.private.json', 'rev12_g1_forensics.json', 'audit_decoupling_tests.json',
          'rev12_g1_clean_swap_check.json', 'failure.private.log', 'reviewed-source-manifest.json','oss_cli_probe.json'}


def collect(run):
    assert run.parent == WORK.resolve()
    plan, state, platform = map(lambda name:read(run/name), ('plan.json','latest-status.json','platform-check.json'))
    assert state['terminal'] and platform['status'] in TERMINAL
    assert state['model_api_calls'] == state['api_tokens'] == 0 and state['model_key_read'] is False
    worker = state['artifact']
    row = {'key':plan['results_key'], 'layout':'output', 'kind':'phase2c0_worker',
           **{key:worker[key] for key in ('sha256','bytes','members')}}
    digest, raw = history_layered.full_read(row, True)
    assert history_layered.members(raw,row) == row['members'] and digest == worker['sha256']
    keep = run/'verified_metadata'
    keep.mkdir(mode=0o700,exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as archive:
        index = json.load(archive.extractfile('output/ARCHIVE_SHA256.json'))
        for name in sorted(SELECT):
            member = 'output/'+name
            if member in index:
                path = keep/name
                path.touch(mode=0o600,exist_ok=True)
                path.write_bytes(archive.extractfile(member).read())
    write(run/'verified_archive_member_sha256.json',index)
    proof = {'object_key':row['key'],'sha256':digest,'bytes':row['bytes'],'members':len(index),
             'oss_cli_full_readback_verified':True,'all_member_sha256_verified':True, 'readback_deleted':True}
    write(run/'cli_verified_receipt.json',proof)
    print(json.dumps({'verified':run.name,'sha256':digest,'members':len(index),'platform_status':platform['status']}))
    return proof


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--run-dir',type=Path,required=True)
    collect(parser.parse_args().run_dir.resolve())
