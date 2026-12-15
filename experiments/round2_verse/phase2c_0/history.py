"""Full CLI rereads and immutable prefix verification before Phase 2C-0."""
import argparse
import io
import json
import subprocess
import tarfile

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch.history import listing
from ..phase2b_rev8_resume import history_layered
from .common import (BASELINE, G_DIFF_SHA, NAME, PUBLIC, REV12_ARCHIVES, REV12_PUBLIC,
                     REV12_WORK, ROOT, WORK, read, sha, write)


def required_archives():
    rows = read(REV12_WORK / 'archive_receipts.json')
    assert len(rows) == 30
    for name, digest in REV12_ARCHIVES.items():
        if name == 'delivery':
            receipt = read(REV12_PUBLIC / 'delivery_archive.json')
            key, layout = PREFIX + receipt['object_suffix'], 'delivery'
        else:
            receipt = read(REV12_WORK / name / 'cli_verified_receipt.json')
            key, layout = receipt['object_key'], 'output'
        assert receipt['sha256'] == digest and receipt['all_member_sha256_verified']
        rows.append({'key': key, 'layout': layout, 'kind': 'closed_ee241d3',
                     **{field: receipt[field] for field in ('sha256', 'bytes', 'members')}})
    assert len({row['key'] for row in rows}) == 33
    return rows


def inspect_micro(raw, row):
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        index = json.load(archive.extractfile('output/ARCHIVE_SHA256.json'))
        member = index['output/smoke_g.diff']
        assert member['sha256'] == G_DIFF_SHA and member['bytes'] == 14058
        ledger = json.load(archive.extractfile('output/ledger_export.json'))
        assert (len(ledger['events']), ledger['confirmed_tokens'], ledger['confirmed_plus_retained_reservations']) == (2512, 24594297, 24894297)
        write(WORK / 'rev12_micro_member_index.json', {'archive': row, 'members': index})


def verify(metadata_only=False):
    assert subprocess.check_output(['git', 'rev-parse', 'HEAD'], text=True).strip() == BASELINE
    assert not subprocess.check_output(['git', 'diff', 'HEAD', '--name-only']).strip()
    WORK.mkdir(parents=True, exist_ok=True, mode=0o700)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    tracked = {p: sha(ROOT / p) for p in subprocess.check_output(['git', 'ls-files', '-z']).decode().split('\0') if p}
    tracking_path = WORK / 'historical_git_sha256.json'
    if tracking_path.exists():
        assert read(tracking_path) == tracked
    else:
        write(tracking_path, tracked)
    current = listing()
    established = read(REV12_WORK / 'oss_metadata_baseline.json')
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
            count = history_layered.members(raw, {**row, 'kind': 'phase2c0_history'}) if raw is not None else None
            receipts.append({**row, 'oss_cli_full_readback_verified': True,
                             'all_member_sha256_verified': count is not None})
            if digest == REV12_ARCHIVES['verse-rev12-micro-v1']:
                inspect_micro(raw, row)
        write(receipts_path, receipts)
    assert len(receipts) == 33
    count = sum(r['all_member_sha256_verified'] for r in receipts)
    assert count == 30
    write(PUBLIC / 'historical_integrity.json', {'status': 'passed', 'historical_Git_files_verified': len(tracked),
          'all_old_metadata_rows_verified': len(previous), 'full_cli_checks': len(receipts),
          'full_member_verification_checks': count, 'fixed_samples': len(receipts)-count,
          'archive_receipts_sha256': sha(receipts_path), 'baseline_commit': BASELINE,
          'older_884_carried_from_verified_b45de92_anchor': True, 'rev12_archives_full_verified': 3, 'model_calls': 0})
    print(json.dumps(read(PUBLIC / 'historical_integrity.json')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--metadata-only', action='store_true')
    verify(parser.parse_args().metadata_only)
