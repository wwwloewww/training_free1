import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class SplitTests(unittest.TestCase):
    def test_frozen_sizes_and_disjoint_ids(self):
        manifest = json.loads((ROOT / 'results/round1/stage1a_smoke/split_manifest.json').read_text())
        for domain, record in manifest['domains'].items():
            seen = set()
            for name in ('train', 'val', 'test'):
                ids = record['official'][name]['ids']
                self.assertEqual(len(ids), 100)
                self.assertEqual(len(set(ids)), 100)
                self.assertFalse(seen.intersection(ids))
                seen.update(ids)
            seen = set()
            for name, split in record['splits'].items():
                ids = split['ids']
                self.assertEqual(len(ids), 50)
                self.assertEqual(len(set(ids)), 50)
                self.assertFalse(seen.intersection(ids))
                seen.update(ids)
                self.assertFalse(set(ids).intersection(record['official']['test']['ids']))

    def test_evolution_data_has_no_test_files_and_hashes_match(self):
        import hashlib
        manifest = json.loads((ROOT / 'results/round1/stage1a_smoke/split_manifest.json').read_text())
        data = ROOT / 'work/evolution_data'
        self.assertEqual(list(data.rglob('*test*')), [])
        for domain, record in manifest['domains'].items():
            for name, split in record['splits'].items():
                path = data / domain / (name + '.csv')
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), split['sha256'])
