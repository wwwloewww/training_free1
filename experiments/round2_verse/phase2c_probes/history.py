"""Read-only history verification and scoped abort of incomplete uploads."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import io
import json
import subprocess
import tarfile

from oss2 import MultipartUploadIterator
from infra.oss import BUCKET, PREFIX
from ..phase2c_0 import history as prior
from ..phase2c_0.common import ROOT, read, sha, write
from ..phase2c_0.prefetch import direct_store
from ..phase2b_rev8_resume import history_layered

BASELINE = '84a878ad1149ee1e9a59aef5c3a7aaf03e3699f2'
NAME = 'phase2c_probes'
WORK = ROOT / 'work/round2_verse' / NAME
PUBLIC = ROOT / 'results/round2_verse' / NAME
OWN = f'oss://{BUCKET}/{PREFIX}round2_verse/{NAME}/'
CLOSED = PREFIX + 'round2_verse/phase2c_0/'
ORIGINAL = 'cb6602ecc5dfd927899a97bd045ccccd9016ba839a79b070d77f4b7a429877e1'
RETEST = '82002e5cfee9d84c5c5e0cb52cd7da549a8741d3b93fff4b1c019118a2abbb64'


def verify_git(allow_log_append=False):
    tree = subprocess.check_output(['git', 'ls-tree', '-r', '-z', BASELINE], cwd=ROOT)
    count = 0
    for row in tree.split(b'\0'):
        if not row:
            continue
        entry, path = row.split(b'\t', 1)
        mode, kind, blob = entry.decode().split()
        path = path.decode()
        if kind != 'blob':
            raise RuntimeError('Unexpected baseline Git object type')
        original = subprocess.check_output(['git', 'cat-file', 'blob', blob], cwd=ROOT)
        current = ROOT / path
        if mode == '120000':
            assert current.is_symlink() and bytes(current.readlink()) == original
        elif path == 'LOG.md' and allow_log_append:
            assert current.read_bytes().startswith(original)
        else:
            assert current.is_file() and not current.is_symlink() and current.read_bytes() == original, path
            assert bool(current.stat().st_mode & 0o111) == (mode == '100755'), path
        count += 1
    return count


def archived_rows():
    rows = prior.required_archives()
    previous = ROOT / 'results/round2_verse/phase2c_0'
    original, retest = read(previous / 'delivery_archive.json'), read(previous / 'rock_retest.json')['archive']
    for record, digest in ((original, ORIGINAL), (retest, RETEST)):
        assert record['sha256'] == digest and record['all_member_sha256_verified']
        rows.append({**record, 'key': PREFIX + record['object_suffix'], 'kind': 'phase2c_probes_history',
                     'layout': 'delivery'})
    shutdown = read(previous / 'final_process_shutdown.json')
    archives = {}
    for receipt in (ROOT / 'work/round2_verse/phase2c_0').glob('*/cli_verified_receipt.json'):
        record = read(receipt)
        assert record['all_member_sha256_verified']
        archives[record['sha256']] = {**record, 'key': record['object_key'], 'kind': 'phase2c_probes_history',
                                      'layout': 'output'}
    for task in shutdown['nebula_tasks']:
        rows.append(archives[task['private_archive_sha256']])
    assert len({row['key'] for row in rows}) == len(rows)
    return rows


def check_archive(row):
    digest, raw = history_layered.full_read(row, row['layout'] != 'opaque')
    count = history_layered.members(raw, {**row, 'kind': 'phase2c_probes_history'}) if raw is not None else None
    ledger = None
    if digest == prior.REV12_ARCHIVES['verse-rev12-micro-v1']:
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
            data = archive.extractfile('output/ledger_export.json').read()
        value = json.loads(data)
        assert len(value['events']) == 2512
        assert value['confirmed_plus_retained_reservations'] == 24894297
        ledger = {'rows': 2512, 'charged_tokens': 24894297, 'sha256': sha256(data).hexdigest()}
    print(f'Archive verified {digest[:12]} ({count} members)', flush=True)
    return {'sha256': digest, 'bytes': row['bytes'], 'members_verified': count, 'ledger': ledger}


def verify_older_archive_anchor(current):
    seal = ROOT / 'work/round2_verse/phase2b_rev2'
    receipt = read(ROOT / 'results/round2_verse/phase2b_rev2/historical_integrity.json')
    anchor_path = seal / 'historical_archive_cli_receipts.jsonl'
    archive_audit = receipt['archive_audit']
    assert sha(anchor_path) == archive_audit['receipt_file_sha256']
    anchor = [json.loads(line) for line in anchor_path.read_text().splitlines()]
    assert len(anchor) == len({row['key'] for row in anchor}) == archive_audit['historical_archive_count'] == 884
    assert sum(row['bytes'] for row in anchor) == archive_audit['whole_archive_bytes']
    assert all(row['oss_cli_full_readback_verified'] and row['prior_sha_matches'] for row in anchor)
    metadata = history_layered.metadata((seal / 'historical_oss_before.txt').read_text())
    assert history_layered.canonical(metadata) == receipt['metadata_and_git_audit']['old_object_metadata_sha256']
    assert all(current.get(key) == value for key, value in metadata.items())
    assert all('oss://' + BUCKET + '/' + row['key'] in metadata for row in anchor)
    return {'sealed_full_cli_receipts': len(anchor), 'historical_bytes': archive_audit['whole_archive_bytes'],
            'receipt_file_sha256': archive_audit['receipt_file_sha256'], 'current_metadata_verified': len(metadata)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--final-check', action='store_true')
    final = parser.parse_args().final_check
    WORK.mkdir(parents=True, exist_ok=True, mode=0o700)
    PUBLIC.mkdir(parents=True, exist_ok=True)
    n_files = verify_git(allow_log_append=final)
    current = {k: v for k, v in prior.listing().items() if not k.startswith(OWN)}
    baseline = WORK / 'historical_oss_metadata.private.json'
    older = verify_older_archive_anchor(current)
    if final:
        assert current == read(baseline)
        receipt = read(PUBLIC / 'historical_integrity.json')
        receipt.update(final_git_files_verified=n_files, final_metadata_unchanged=True, older_archives=older)
    else:
        old = read(prior.REV12_WORK / 'oss_metadata_baseline.json')
        assert all(current.get(k) == value for k, value in old.items())
        if baseline.exists():
            assert current == read(baseline)
        else:
            write(baseline, current)
        with ThreadPoolExecutor(max_workers=3) as pool:
            verified = list(pool.map(check_archive, archived_rows()))
        ledger, = [row['ledger'] for row in verified if row['ledger'] is not None]
        receipt = {'status': 'passed', 'baseline_commit': BASELINE, 'git_files_verified': n_files,
                   'old_oss_metadata_rows': len(current), 'previous_metadata_rows_checked': len(old),
                   'archives_verified': verified, 'older_archives': older, 'phase2b_ledger': ledger, 'model_calls': 0}
    write(PUBLIC / 'historical_integrity.json', receipt)


if __name__ == '__main__':
    main()
