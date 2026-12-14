"""Full CLI rereads and immutable prefix verification before Rev9 admission."""
import argparse
import hashlib
import io
import json
import subprocess
import tarfile

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch.history import listing
from ..phase2b_rev8_resume import history_layered
from .common import (ATTACHMENT, ATTACHMENT_SHA, BASELINE, CALIBRATION_SHA, DELIVERY_SHA,
                     EPISODES, LEDGER, NAME, PRIOR, PRIOR_PAID, PRIOR_PUBLIC, PRIOR_ZERO, PUBLIC,
                     ROOT, WORK, ZERO_SHA, read, sha, write)


def required_archives():
    rows = read(PRIOR / 'archive_receipts.json')
    assert len(rows) == 19
    for run, expected in ((PRIOR_ZERO, ZERO_SHA), (PRIOR_PAID, CALIBRATION_SHA)):
        r = read(run / 'cli_verified_receipt.json')
        assert r['sha256'] == expected
        rows.append({'key': r['object_key'], 'sha256': expected, 'bytes': r['bytes'],
                     'members': r['members'], 'kind': 'accepted_b45de92_worker', 'layout': 'output'})
    r = read(PRIOR_PUBLIC / 'delivery_archive.json')
    assert r['sha256'] == DELIVERY_SHA
    rows.append({'key': PREFIX + r['object_suffix'], 'sha256': DELIVERY_SHA, 'bytes': r['bytes'],
                 'members': r['members'], 'kind': 'accepted_b45de92_delivery', 'layout': 'delivery'})
    return rows


def verify(metadata_only=False):
    assert sha(ATTACHMENT) == ATTACHMENT_SHA
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() == BASELINE
    assert not subprocess.check_output(['git', 'diff', 'HEAD', '--name-only']).strip()
    tracked = {p: sha(ROOT / p) for p in subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0') if p}
    tracking_path = WORK / 'historical_git_sha256.json'
    if tracking_path.exists():
        assert read(tracking_path) == tracked
    else:
        write(tracking_path, tracked)
    current = listing()
    established = read(PRIOR / 'oss_metadata_baseline.json')
    own = 'oss://' + BUCKET + '/' + PREFIX + f'round2_verse/{NAME}/'
    snapshot = WORK / 'oss_metadata_baseline.json'
    if snapshot.exists():
        previous = read(snapshot)
    else:
        previous = {path: info for path, info in current.items() if not path.startswith(own)}
        write(snapshot, previous)
    mismatches = sorted({key for old in (established, previous) for key, info in old.items() if current.get(key) != info})
    if mismatches:
        write(PUBLIC / 'historical_integrity_anomaly.json', {'status': 'failed_closed', 'keys': mismatches})
        raise RuntimeError('Historical object metadata drift')
    assert all(path.startswith(own) for path in current.keys() - previous.keys())
    rows = required_archives()
    receipts_path = WORK / 'archive_receipts.json'
    if metadata_only:
        receipts = read(receipts_path)
        assert [(r['key'],r['sha256']) for r in rows] == [(r['key'],r['sha256']) for r in receipts]
    else:
        receipts = []
        for row in rows:
            digest, raw = history_layered.full_read(row, row['layout'] != 'opaque')
            assert digest == row['sha256']
            count = history_layered.members(raw, {**row, 'kind': 'rev9_history'}) if raw is not None else None
            receipts.append({**row, 'oss_cli_full_readback_verified': True,
                             'all_member_sha256_verified': count is not None})
            if digest == CALIBRATION_SHA:
                earlier = read(PRIOR_PAID / 'verified_archive_member_sha256.json')
                wanted = (EPISODES, LEDGER, 'output/episode_telemetry.private.json',
                          'output/ledger_export.json', 'output/rejections.json')
                with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
                    for name in wanted:
                        content = archive.extractfile(name).read()
                        assert len(content) == earlier[name]['bytes']
                        assert hashlib.sha256(content).hexdigest() == earlier[name]['sha256']
                write(WORK / 'prior_calibration_members.json', {name: earlier[name] for name in wanted})
        write(receipts_path, receipts)
    assert len(receipts) == 22
    count = sum(r['all_member_sha256_verified'] for r in receipts)
    assert count == 19
    write(PUBLIC / 'historical_integrity.json', {'status': 'passed', 'historical_Git_files_verified': len(tracked),
          'all_old_metadata_rows_verified': len(previous), 'full_cli_checks': len(receipts),
          'full_member_verification_checks': count, 'fixed_samples': len(receipts)-count,
          'archive_receipts_sha256': sha(receipts_path), 'baseline_commit': BASELINE,
          'older_884_carried_from_verified_b45de92_anchor': True, 'model_calls': 0})
    print(json.dumps(read(PUBLIC / 'historical_integrity.json')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--metadata-only', action='store_true')
    verify(parser.parse_args().metadata_only)
