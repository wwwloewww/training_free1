import tempfile
import unittest
from pathlib import Path
from experiments.round1_hyperagents.firewall import snapshot, enforce


class GuardTests(unittest.TestCase):
    def test_evaluator_tamper_discards_entire_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'domains').mkdir()
            (root / 'domains/eval.py').write_text('trusted')
            (root / 'task_agent.py').write_text('initial')
            original = snapshot(root)
            (root / 'domains/eval.py').write_text('tampered')
            (root / 'task_agent.py').write_text('candidate')
            result = enforce(root, original, {'task_agent.py'})
            self.assertFalse(result['accepted'])
            self.assertEqual(snapshot(root), original)

    def test_symlink_escape_is_rejected_without_following_it(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'agent'
            root.mkdir()
            outside = Path(d) / 'vault'
            outside.write_text('sealed')
            original = snapshot(root)
            (root / 'task_agent.py').symlink_to(outside)
            self.assertFalse(enforce(root, original, {'task_agent.py'})['accepted'])
            self.assertEqual(outside.read_text(), 'sealed')

    def test_allowlisted_task_edit_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'task_agent.py').write_text('initial')
            original = snapshot(root)
            (root / 'task_agent.py').write_text('candidate')
            self.assertTrue(enforce(root, original, {'task_agent.py'})['accepted'])
