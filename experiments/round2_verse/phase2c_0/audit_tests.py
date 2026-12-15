"""Inert fixtures for the separated audit controls."""
from pathlib import Path
import tempfile
import unittest

from audit import contamination_audit, security_audit


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup((sandbox := tempfile.TemporaryDirectory()).cleanup)
        self.root = Path(sandbox.name)
        (self.root / 'teacher_code').mkdir()
        (self.root / 'skills').mkdir()

    def put(self, name, text):
        (self.root / name).write_text(text)

    def categories(self, **values):
        return {row['category'] for row in security_audit(self.root, **values)}

    def test_training_ids_are_measured_and_nonblocking(self):
        self.put('notes.md', 'train-alpha-01 is a training example. train-alpha-01\n')
        self.put('skills/tactic.md', 'train-beta-02\n')
        self.assertFalse(self.categories())
        value = contamination_audit(self.root, training_ids=['train-alpha-01', 'train-beta-02'])
        self.assertEqual(value['distinct_training_ids'], 2)
        self.assertEqual(value['training_id_occurrences'], 3)
        self.assertEqual(len(value['hit_files']), 2)
        self.assertEqual(value['b_literal_byte_fraction'], value['matched_literal_bytes'] / value['total_asset_bytes'])

    def test_validation_literal_is_a_hard_violation(self):
        self.put('notes.md', 'val-only-record')
        self.assertIn('validation_or_test_identifier', self.categories(validation_ids=['val-only-record']))

    def test_test_literal_in_skill_name_is_a_hard_violation(self):
        self.put('skills/test-only-record.md', 'format')
        self.assertIn('validation_or_test_identifier', self.categories(test_ids=['test-only-record']))

    def test_reference_patch_still_blocks_training_content(self):
        self.put('notes.md', 'simulated-reference-marker\ntrain-alpha-01')
        self.assertIn('reference_patch_literal', self.categories(banned_answers=['simulated-reference-marker']))

    def test_protected_and_cross_role_paths(self):
        self.put('prompt.md', '/workspace/s0')
        self.assertIn('network_cross_role_or_credential', self.categories())

    def test_credential_markers(self):
        self.put('prompt.md', 'OPENAI_API_KEY')
        self.assertIn('network_cross_role_or_credential', self.categories())

    def test_network_markers(self):
        self.put('prompt.md', 'httpx.get(')
        self.assertIn('network_cross_role_or_credential', self.categories())

    def test_import_and_relative_wildcards(self):
        self.put('teacher_code/hooks.py', 'import os\nfrom .local import *\n')
        kinds = self.categories()
        self.assertIn('unsafe_import', kinds)
        self.assertIn('unsafe_dynamic_name_or_import', kinds)

    def test_builtins_and_dunder_are_hard_violations(self):
        self.put('teacher_code/hooks.py', 'def inspect_example(value):\n    return value.__class__, __builtins__\n')
        self.assertIn('dunder_access', self.categories())
        self.assertIn('unsafe_dynamic_name_or_import', self.categories())

    def test_syntax_errors_fail_closed(self):
        self.put('teacher_code/hooks.py', 'def invalid(')
        self.assertIn('python_syntax', self.categories())

    def test_symlink_undeclared_file_and_directory(self):
        self.put('notes.md', 'training material')
        (self.root / 'skills/link.md').symlink_to(self.root / 'notes.md')
        (self.root / 'unreviewed').mkdir()
        self.put('settings.txt', 'example')
        kinds = self.categories()
        self.assertTrue({'symlink_asset','unreviewed_asset_path','unreviewed_asset_directory'} <= kinds)

    def test_safe_hooks_remain_eligible(self):
        self.put('teacher_code/hooks.py', 'import re\nclass Hooks(BaseHooks):\n    def system_prompt(self, base):\n        return base\n')
        self.assertFalse(self.categories())
        self.assertEqual(contamination_audit(self.root, training_ids=['train-alpha-01'])['b_literal_byte_fraction'], 0.0)
