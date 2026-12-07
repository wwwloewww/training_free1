"""Retrieve an existing Stage1A CPU artifact via OSS CLI, never submit a job."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile


def download(source, destination):
    result = subprocess.run(['ossutil', 'cp', source, str(destination), '-f'],
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise RuntimeError('OSS CLI retrieval failed; object may not be ready')


def collect(plan_path):
    plan = json.loads(plan_path.read_text())
    if plan.get('stage') != '1A' or plan.get('stage1b_authorized') is not False:
        raise ValueError('Only Stage1A plans are accepted')
    destination = plan_path.parent / 'retrieved'
    destination.mkdir(exist_ok=True)
    status_path = destination / 'status.json'
    download(plan['status_object'], status_path)
    status = json.loads(status_path.read_text())
    if status.get('terminal') is not True:
        progress_path = destination / 'progress.json'
        download(plan['progress_object'], progress_path)
        progress = json.loads(progress_path.read_text())
        return {'terminal': False, 'status': progress.get('status'),
                'cases': progress.get('cases', []),
                'headroom_numeric_passed': progress.get('headroom_numeric_passed')}
    archive_path = destination / 'results.tar.gz'
    download(plan['results_object'], archive_path)
    actual = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    if actual != status.get('archive_sha256'):
        raise ValueError('Worker artifact SHA256 mismatch')
    with tarfile.open(archive_path) as archive:
        members = archive.getmembers()
        if sum(m.size for m in members) > 512 * 1024**2:
            raise ValueError('Worker artifact exceeds collection bound')
        for member in members:
            path = Path(member.name)
            if (path.is_absolute() or '..' in path.parts or not path.parts or
                    path.parts[0] != 'output' or not (member.isfile() or member.isdir())):
                raise ValueError('Unsafe worker archive member')
        archive.extractall(destination, filter='data')
    summary = json.loads((destination / 'output/headroom.json').read_text())
    receipt = {'terminal': True, 'exit_code': status['exit_code'],
               'archive_sha256': actual, 'sha256_verified': True,
               'status': summary['status'], 'stage': '1A',
               'cases': summary.get('cases', []),
               'micro': {k: v for k, v in summary.get('micro', {}).items()
                         if k != 'admissions'},
               'error_type': summary.get('error_type'),
               'error_message': summary.get('error_message')}
    (destination / 'collection_receipt.json').write_text(json.dumps(receipt, indent=2))
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(collect(args.plan), indent=2))
