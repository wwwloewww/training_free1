"""Verify all OSS bytes and members, and keep a narrow metadata allowlist."""
import argparse
import io
import json
from pathlib import Path
import tarfile

from ..phase2b_rev8_resume import history_layered
from .common import CALIBRATION, MICRO, ZERO, read, write

SAFE = {
    'unit_tests.json', 'unit_tests_2b.new.json', 'engine_reaping_preflight.json', 'task_image_preflight.json',
    'approved_budget_preflight.json', 'rev11_domain_routing.json', 'imo_rev9_autopsy.json',
    'frozen-s0-imo-manifest.json', 's0_calibration_swe.private.json', 's0_calibration_imo.private.json',
    'ledger_export.json', 'ledger_carry_receipt.json', 'ledger_policy_migration.json', 'client_dispatches.json',
    'historical_ledger_rows_unchanged.json', 'stage_program_summary.private.json', 'worker_summary.json',
    'rejections.json', 'smoke_g.diff', 'smoke_g.export.json', 'smoke_round_summary.private.json',
    'smoke_abc_dryrun.private.json', 'micro_selection.private.json', 'episode_telemetry.private.json',
    'actual_role_lifetimes.private.json', 'rev11-offline-autopsy-and-budget.log',
    'rev11-native-domain-routing.log', 'PID_isolation.json', 'UID_negative_isolation.json',
    's0_integrity_pre_call.json', 'phase2b_rev8_resume_dual_rail_fixture.json',
}


def collect(run):
    assert run in (ZERO, CALIBRATION, MICRO)
    proof_path = run / 'cli_verified_receipt.json'
    if proof_path.exists():
        return read(proof_path)
    status = read(run / 'latest-status.json')
    official = read(run / 'platform-check.json')
    assert status['terminal'] and official['status'] in {'SUCCESS', 'FAILED', 'KILLED', 'STOPPED'}
    plan = read(run / 'plan.json')
    record = status['artifact']
    row = {'key': plan['results_key'], 'layout': 'output', 'kind': 'rev11_worker',
           **{key: record[key] for key in ('bytes', 'sha256', 'members')}}
    digest, raw = history_layered.full_read(row, True)
    assert history_layered.members(raw, row) == row['members']
    selected = []
    meta = run / 'verified_metadata'
    meta.mkdir(mode=0o700, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        index = json.load(archive.extractfile('output/ARCHIVE_SHA256.json'))
        for name in sorted(SAFE):
            key = 'output/' + name
            if key in index:
                path = meta / name
                path.write_bytes(archive.extractfile(key).read())
                selected.append(key)
        if run == MICRO:
            for member in archive.getmembers():
                path = Path(member.name)
                candidate = member.name.startswith('output/real-job/candidate-h1/') and path.suffix in ('.py', '.md')
                image_metadata = member.name.startswith('output/task-image-diagnostics/') and path.suffix == '.json'
                if member.isfile() and (candidate or image_metadata or path.name == 'launch_failure_metadata.json'):
                    destination = meta / path.relative_to('output')
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.extractfile(member).read())
                    selected.append(member.name)
    write(run / 'verified_archive_member_sha256.json', index)
    proof = {'object_key': row['key'], 'sha256': digest, 'bytes': row['bytes'], 'members': row['members'],
             'oss_cli_full_readback_verified': True, 'all_member_sha256_verified': True,
             'readback_deleted': True, 'retained_metadata_files': selected}
    write(proof_path, proof)
    return proof


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--run-dir', type=Path, required=True)
    print(collect(parser.parse_args().run_dir.resolve())['sha256'])
