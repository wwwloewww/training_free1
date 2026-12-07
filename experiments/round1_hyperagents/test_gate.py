import tempfile
import unittest
from pathlib import Path
from experiments.round1_hyperagents.gate import evaluate


class GateTests(unittest.TestCase):
    def test_missing_evidence_is_not_a_pass(self):
        with tempfile.TemporaryDirectory() as d:
            result = evaluate(Path(d))
            self.assertFalse(result['acceptance_passed'])
            self.assertFalse(result['stage1b_authorized'])

    def test_probe_is_not_acceptance(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'bailian_probe.json').write_text('{"status":"probe_only_not_stage1a_acceptance"}')
            self.assertFalse(evaluate(root)['checks']['bailian_probe']['passed'])
