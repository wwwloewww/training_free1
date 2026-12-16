"""Freeze source selections without opening Cell 1 or the test vault."""

from .history import PUBLIC, ROOT, WORK, read, sha, write
from .orchestrator import freeze_source_split


def main():
    source = ROOT / 'results/round2_verse/phase2a_preflight/compatibility_freeze.json'
    split = freeze_source_split(read(source)['rows'])
    target = WORK / 'source_split.private.json'
    if target.exists():
        assert read(target) == split
    else:
        write(target, split)
    write(PUBLIC / 'source_split_freeze.json', {
        'source_manifest_sha256': sha(source), 'private_split_sha256': sha(target),
        'train_counts': {seed: len(ids) for seed, ids in split['seeds'].items()},
        'shared_validation_count': len(split['validation']),
        'final_validation_count': len(split['final_validation']),
        'train_overlap': 0, 'validation_overlap': 0, 'model_calls': 0,
    })


if __name__ == '__main__':
    main()
