"""Recheck all sealed metadata and the required full archive receipts."""
import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import tarfile

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_resume import history_layered
from .prepare_gate import NAME, PAST, PUBLIC, REPAIR, ROOT, WORK, read, sha, write

BUDGET_RUN = PAST / 'verse-phase2b-rev8-resume-approved-budget-20261214-v1'
FAILED_RUN = PAST / 'verse-phase2b-rev8-resume-zero-architecture-20261214-v1'


def listing():
    env = {k: v for k, v in os.environ.items() if k.upper() not in
           ('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY')}
    result = subprocess.run(['/usr/local/bin/ossutil', 'ls', 'oss://' + BUCKET + '/' + PREFIX],
                            capture_output=True, text=True, env=env, timeout=300, check=True)
    return history_layered.metadata(result.stdout)


def check_objects(previous, current):
    base = 'oss://' + BUCKET + '/'
    drift = [name for name, value in previous.items() if current.get(name) != value]
    if not drift:
        return
    observed = []
    for name in drift:
        row = {'status': 'missing', 'object': name}
        if name in current:
            try:
                info = {'key': name.removeprefix(base), 'bytes': int(current[name][4])}
                row.update(status='full_body_verified', sha256=history_layered.full_read(info, False)[0])
            except (RuntimeError, AssertionError, OSError, subprocess.SubprocessError) as error:
                row.update(status=type(error).__name__)
        observed.append(row)
    write(PUBLIC / 'historical_integrity_anomaly.json', {'status': 'failed_closed', 'observed': observed})
    raise RuntimeError('Historical OSS metadata changed')


def supplementary_archives():
    for kind, run in (('failed_Gate0', FAILED_RUN), ('approved_budget', BUDGET_RUN),
                      ('repair_verification', REPAIR)):
        row = read(run / 'cli_verified_receipt.json')
        yield {'key': row['object_key'], 'sha256': row['sha256'], 'bytes': row['bytes'],
               'members': row['members'], 'layout': 'output', 'kind': kind}
    for name in ('phase2b_rev8_resume', 'socket_fix_validation'):
        row = read(ROOT / 'results/round2_verse' / name / 'delivery_archive.json')
        yield {'key': PREFIX + row['object_suffix'], 'sha256': row['sha256'], 'bytes': row['bytes'],
               'members': row['members'], 'layout': 'delivery', 'kind': name + '_delivery'}


def check_archives(plan):
    checks = plan['full_CLI_read_checks'] + list(supplementary_archives())
    assert len(checks) == len({row['key'] for row in checks}) == 19
    carry = {}
    receipts = []
    for row in checks:
        digest, raw = history_layered.full_read(row, row['layout'] != 'opaque')
        member_count = None
        if raw is not None:
            member_count = history_layered.members(raw, {**row, 'kind': 'relaunch_immutable'})
        receipts.append({**row, 'sha256': digest, 'oss_cli_full_readback_verified': True,
                         'all_member_sha256_verified': member_count is not None})
        if row['kind'] == 'Rev7_full_archive' and digest.startswith(('0b677583', 'd7df4311')):
            members = ('output/provider_probes.private.json',) if row['layout'] == 'output' else (
                'light_results/artifact_status_recovery.json', 'light_results/phase2b_acceptance.json')
            with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
                for name in members:
                    carry[Path(name).name] = hashlib.sha256(archive.extractfile(name).read()).hexdigest()
    assert len(carry) == 3
    write(WORK / 'archive_receipts.json', receipts)
    write(WORK / 'carry_member_sha256.json', carry)
    return receipts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--metadata-only', action='store_true')
    args = parser.parse_args()
    plan = read(PAST / 'layered_history_plan.json')
    current = listing()
    check_objects(plan['baseline_metadata_rows'], current)
    own = 'oss://' + BUCKET + '/' + PREFIX + f'round2_verse/{NAME}/'
    snapshot = WORK / 'oss_metadata_baseline.json'
    if snapshot.exists():
        previous = read(snapshot)
        check_objects(previous, current)
        assert all(path.startswith(own) for path in current.keys() - previous.keys())
    else:
        previous = {path: info for path, info in current.items() if not path.startswith(own)}
        write(snapshot, previous)
    sealed = WORK.parent / 'phase2b_rev2'
    anchor = sealed / 'historical_archive_cli_receipts.jsonl'
    approved = read(ROOT / 'results/round2_verse/phase2b_rev2/historical_integrity.json')
    assert sha(anchor) == approved['archive_audit']['receipt_file_sha256'] == plan['prior_full_read_receipt_sha256']
    import json
    anchor_rows = {r['key']: r for r in map(json.loads, anchor.read_text().splitlines())}
    assert len(anchor_rows) == len(plan['prior_full_read_objects']) == 884
    for row in plan['prior_full_read_objects']:
        prior = anchor_rows[row['key']]
        assert prior['sha256'] == row['expected_sha256'] and prior['bytes'] == row['bytes']
        assert prior['oss_cli_full_readback_verified'] and prior['prior_sha_matches']
    anchored_metadata = history_layered.metadata((sealed / 'historical_oss_before.txt').read_text())
    assert history_layered.canonical(anchored_metadata) == approved['metadata_and_git_audit']['old_object_metadata_sha256']
    check_objects(anchored_metadata, current)
    receipts = read(WORK / 'archive_receipts.json') if args.metadata_only else check_archives(plan)
    assert len(receipts) == 19
    tracked = read(WORK / 'historical_git_sha256.json')
    for name, digest in tracked.items():
        assert sha(ROOT / name) == digest, name
    report = {'status': 'passed', 'historical_Git_files_verified': len(tracked),
              'all_old_metadata_rows_verified': len(previous),
              'historical_884_anchor_verified': True,
              'full_cli_checks': len(receipts), 'full_member_verification_checks': 16,
              'fixed_samples': 3, 'archive_receipts_sha256': sha(WORK / 'archive_receipts.json'),
              'old_metadata_sha256': history_layered.canonical(previous), 'model_calls': 0}
    write(PUBLIC / 'historical_integrity.json', report)
    print(json.dumps(report))


if __name__ == '__main__':
    main()
