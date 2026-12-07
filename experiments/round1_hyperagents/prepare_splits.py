"""Trusted data preparation; never mount this working directory in agents.

Uses upstream curation code verbatim with only its dataset-loader import supplied
by this trusted process. Does not run setup_initial.sh, which evaluates test.
"""
import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys
import types
import urllib.request
import os
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
UPSTREAM = ROOT / 'external/HyperAgents'
SHA = '59a68f672dfb92c74aeb7e61535d776fb36e172d'
DATA_SHA = 'c1ee02e03d4cdb2ab21cd01ac927d895f5287fc8'


def source(path):
    return subprocess.check_output(['git', '-C', str(UPSTREAM), 'show', f'{SHA}:{path}'])


def main():
    trusted = ROOT / 'work/trusted_split_preparation'
    trusted.mkdir(parents=True, exist_ok=True)
    os.chdir(trusted)
    for name in ('paper_review', 'imo'):
        Path('domains', name).mkdir(parents=True, exist_ok=True)
    raw_paper = source('domains/paper_review/dataset.csv')
    Path('domains/paper_review/dataset.csv').write_bytes(raw_paper)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(f'https://raw.githubusercontent.com/google-deepmind/superhuman/{DATA_SHA}/imobench/gradingbench.csv', timeout=60) as response:
        raw_imo = response.read()
    Path('domains/imo/gradingbench.csv').write_bytes(raw_imo)
    harness = types.ModuleType('domains.harness')
    harness.get_dataset = lambda domain: pd.read_csv('domains/paper_review/dataset.csv')
    grading = types.ModuleType('domains.imo.grading_utils')
    grading.GROUND_TRUTH_KEY = 'Reward'
    sys.modules['domains.harness'] = harness
    sys.modules['domains.imo.grading_utils'] = grading
    for path in ('domains/paper_review/curate_subsets.py', 'domains/imo/curate_subsets.py'):
        exec(compile(source(path), path, 'exec'), {'__name__': '__main__'})
    # Vault is outside project and evolution roots; only final evaluator may mount it.
    vault = Path('/private/tmp/trainingfree1-test-vault-59a68f67')
    vault.mkdir(mode=0o700, parents=True, exist_ok=True)
    evolution = ROOT / 'work/evolution_data'
    evolution.mkdir(parents=True, exist_ok=True)
    manifest = {'seed': 42, 'upstream_commit': SHA, 'imo_data_commit': DATA_SHA,
                'raw_sha256': {'paper_review': hashlib.sha256(raw_paper).hexdigest(),
                               'imo_grading': hashlib.sha256(raw_imo).hexdigest()}, 'domains': {}}
    for domain, folder, prefix, idcol in (
        ('paper_review', 'paper_review', 'dataset', 'question_id'),
        ('imo_grading', 'imo', 'gradingbench', 'Grading ID')):
        raw = pd.read_csv(Path('domains', folder, prefix + '.csv'), dtype=str)
        item = {'total_samples': len(raw), 'official': {}, 'splits': {}}
        all_ids = set()
        for split in ('train', 'val', 'test'):
            path = Path('domains', folder, f'{prefix}_filtered_100_{split}.csv')
            frame = pd.read_csv(path, dtype=str)
            ids = list(frame[idcol])
            assert len(ids) == len(set(ids)) == 100
            assert not all_ids.intersection(ids), f'Upstream ID overlap: {domain}/{split}'
            all_ids.update(ids)
            item['official'][split] = {'ids': ids, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
            if split == 'test':
                target = vault / f'{domain}_filtered_100_test.csv'
                if target.exists():
                    assert target.read_bytes() == path.read_bytes()
                    path.unlink()
                else:
                    path.rename(target)
                target.chmod(0o600)
                continue
            order = list(range(100))
            random.Random(42).shuffle(order)
            groups = [(f'source_{split}', order[:50]), (f'swap_id_{split}', order[50:])] if domain == 'paper_review' else [(split, order[:50])]
            for name, positions in groups:
                chosen = frame.iloc[positions]
                dest = evolution / domain / (name + '.csv')
                dest.parent.mkdir(parents=True, exist_ok=True)
                chosen.to_csv(dest, index=False)
                item['splits'][name] = {'ids': list(chosen[idcol]), 'sha256': hashlib.sha256(dest.read_bytes()).hexdigest()}
        manifest['domains'][domain] = item
    output = ROOT / 'results/round1/stage1a_smoke/split_manifest.json'
    encoded = json.dumps(manifest, indent=2, sort_keys=True) + '\n'
    if output.exists():
        assert output.read_text() == encoded, 'Frozen split manifest changed'
    else:
        output.write_text(encoded)
    print('SPLIT_FREEZE_PREPARED: no container isolation acceptance claimed')


if __name__ == '__main__':
    main()
