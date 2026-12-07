"""Regression for a second textbook generation selected from an evolved parent."""
import json
from pathlib import Path
import tempfile
import unittest
from experiments.round1_hyperagents.textbook_coach import parent_history


class TextbookHistoryTests(unittest.TestCase):
    def test_evolved_parent_reads_its_evaluated_training_history(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'initial').mkdir()
            (root/'gen1').mkdir()
            failures = [{'id':'synthetic-training-id','prediction':'reject'}]
            (root/'gen1/train_failures.json').write_text(json.dumps(failures))
            self.assertEqual(json.loads((parent_history(root,'1')/'train_failures.json').read_text()), failures)
            self.assertEqual(parent_history(root,'initial'), root/'initial')
            with self.assertRaises(ValueError):
                parent_history(root,'../validation')
