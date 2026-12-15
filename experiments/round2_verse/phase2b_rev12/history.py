"""Full CLI rereads and immutable prefix verification before Rev12 admission."""
import argparse
import hashlib
import io
import json
import subprocess
import tarfile

from infra.oss import BUCKET, PREFIX
from ..phase2b_rev8_relaunch.history import listing
from ..phase2b_rev8_resume import history_layered
from .common import (BASELINE, CALIBRATION_SHA, EPISODES, LEDGER, NAME, PRIOR_PAID,
                     PUBLIC, REVIEW_ARCHIVES, REVIEW_LEDGER_BYTES, REVIEW_LEDGER_SHA,
                     REVIEW_PUBLIC, REVIEW_WORK, ROOT, WORK, read, sha, write)


def required_archives():
    rows = read(REVIEW_WORK / 'archive_receipts.json')
    assert len(rows) == 26
    for name, digest in REVIEW_ARCHIVES.items():
        if name == 'delivery':
            receipt = read(REVIEW_PUBLIC / 'delivery_archive.json')
            key, layout = PREFIX + receipt['object_suffix'], 'delivery'
        else:
            receipt = read(REVIEW_WORK / name / 'cli_verified_receipt.json')
            key, layout = receipt['object_key'], 'output'
        assert receipt['sha256'] == digest and receipt['all_member_sha256_verified']
        rows.append({'key': key, 'layout': layout, 'kind': 'accepted_5f44aa7',
                     **{field: receipt[field] for field in ('sha256', 'bytes', 'members')}})
    assert len({row['key'] for row in rows}) == 30
    return rows


def inspect_reviewed_results(raw, digest):
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        index = json.load(archive.extractfile('output/ARCHIVE_SHA256.json'))
        if digest == REVIEW_ARCHIVES['verse-rev11-micro-v1']:
            ledger = index[LEDGER]
            assert ledger['sha256'] == REVIEW_LEDGER_SHA and ledger['bytes'] == REVIEW_LEDGER_BYTES
            export = json.load(archive.extractfile('output/ledger_export.json'))
            assert len(export['events']) == 2054 and export['confirmed_tokens'] == 18_656_254
            assert export['confirmed_plus_retained_reservations'] == 18_956_254 and not export['stopped']
            assert len(export['all_ledger_rows_sha256']) == 64
            write(WORK / 'reviewed_ledger.json', {
                'ledger_member': ledger, 'all_ledger_rows_sha256': export['all_ledger_rows_sha256'],
                'archive_sha256': digest, 'prior_calls': 2054,
            })
        elif digest == REVIEW_ARCHIVES['verse-rev11-imo-v1']:
            import ast
            prefix = 'output/reviewed-source-snapshot/'
            domains = archive.extractfile(prefix + 'phase2b_rev8_resume/rev11_domains.py').read().decode()
            module = ast.parse(domains)
            assignment = next(node for node in module.body if isinstance(node, ast.Assign)
                              and any(getattr(target, 'id', None) == 'IMO_BASE_PROMPT' for target in node.targets))
            source_literal = ast.get_source_segment(domains, assignment)
            metrics = json.load(archive.extractfile('output/s0_calibration_imo.private.json'))
            ledger = json.load(archive.extractfile('output/ledger_export.json'))
            fresh = ledger['events'][1721:]
            dispatch = json.load(archive.extractfile('output/client_dispatches.json'))
            assert len(fresh) == len(dispatch) == 10 and all(
                row['stage'] == '2B-2' and row['role'] == 'executor' and row['state'] == 'settled'
                and row['model'] == 'qwen3.7-plus-2026-05-26' for row in fresh)
            assert all(row['previous_dispatch_gap_seconds'] >= 1.0 for row in dispatch[1:])
            assert json.load(archive.extractfile('output/rejections.json')) == []
            assert sum(row['used'] for row in fresh) == 61_520
            assert metrics['n'] == metrics['new_calls'] == 10 and metrics['swe_model_calls'] == 0
            assert metrics['valid_label_rate'] == 1.0 and metrics['exact_label_accuracy'] == 0.6
            assert metrics['offline_grader'] is True and metrics['passed'] is True
            assert all(metrics[key] == 0 for key in (
                'grader_llm_calls', 'unknown_requests', 'firewall_violations', 'protocol_violations',
            ))
            core = ('codec.py', 'codec_core.py', 'native_streaming.py', 'broker.py', 'budget.py')
            write(WORK / 'reviewed_imo_carry.json', {
                'archive_sha256': digest, 'metrics': metrics,
                'official_worker_failed': False,
                'imo_prompt_sha256': hashlib.sha256(ast.literal_eval(assignment.value).encode()).hexdigest(),
                'imo_prompt_source_sha256': hashlib.sha256(source_literal.encode()).hexdigest(),
                'frozen_manifest_sha256': index[prefix + 'frozen-s0-imo-manifest.json']['sha256'],
                'core_sha256': {name: index[prefix + 'phase2b_rev8_resume/' + name]['sha256'] for name in core},
                'dispatch_count_verified': len(dispatch),
            })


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
    established = read(REVIEW_WORK / 'oss_metadata_baseline.json')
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
            count = history_layered.members(raw, {**row, 'kind': 'rev12_history'}) if raw is not None else None
            receipts.append({**row, 'oss_cli_full_readback_verified': True,
                             'all_member_sha256_verified': count is not None})
            if digest in (REVIEW_ARCHIVES['verse-rev11-micro-v1'], REVIEW_ARCHIVES['verse-rev11-imo-v1']):
                inspect_reviewed_results(raw, digest)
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
    assert len(receipts) == 30
    count = sum(r['all_member_sha256_verified'] for r in receipts)
    assert count == 27
    write(PUBLIC / 'historical_integrity.json', {'status': 'passed', 'historical_Git_files_verified': len(tracked),
          'all_old_metadata_rows_verified': len(previous), 'full_cli_checks': len(receipts),
          'full_member_verification_checks': count, 'fixed_samples': len(receipts)-count,
          'archive_receipts_sha256': sha(receipts_path), 'baseline_commit': BASELINE,
          'older_884_carried_from_verified_b45de92_anchor': True, 'rev11_archives_full_verified': 4, 'model_calls': 0})
    print(json.dumps(read(PUBLIC / 'historical_integrity.json')))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--metadata-only', action='store_true')
    verify(parser.parse_args().metadata_only)
