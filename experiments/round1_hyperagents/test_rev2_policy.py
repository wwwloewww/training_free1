import tempfile
import unittest
from pathlib import Path

from experiments.round1_hyperagents.contract_seed import ADDITION, transform
from experiments.round1_hyperagents.edit_policy import editable
from experiments.round1_hyperagents.firewall import enforce, snapshot


class Rev2PolicyTests(unittest.TestCase):
    def test_fixed_textbook_has_no_domain_specific_instructions(self):
        from experiments.round1_hyperagents import textbook_coach
        source = Path(textbook_coach.__file__).read_text().lower()
        for forbidden in ('paper_review', 'imo_grading', 'grading', 'proof', 'rubric', 'accept', 'reject', '审稿', '数学'):
            self.assertNotIn(forbidden, source)

    def test_contract_is_only_a_format_addition_to_official_source(self):
        original = Path('work/s0_pristine/task_agent.py').read_text()
        self.assertEqual(transform(original).replace(ADDITION, '', 1), original)
        self.assertNotIn('grading_guidelines', ADDITION)
        self.assertNotIn('paper_text', ADDITION)

    def test_common_runtime_and_new_helpers_are_allowed(self):
        for name in ('utils/common.py', 'agent/llm_withtools.py', 'helpers/new_tool.py', 'helper.py', 'tools/run.sh'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                initial = snapshot(root)
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text('candidate')
                self.assertTrue(enforce(root, initial, {name} if editable(name) else set())['accepted'])

    def test_all_protected_edits_discard_the_entire_candidate(self):
        for name in ('domains/report.py', 'domains/imo/grading_utils.py', 'infra/proxy/service.py',
                     'proxy/config.json', 'model_map.json', 'private-rpc.json', 'selector.py',
                     'test_vault/sealed.csv', '../escape.py'):
            with self.subTest(name=name):
                self.assertFalse(editable(name))
            if '..' in Path(name).parts:
                continue
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'task_agent.py').write_text('initial')
                initial = snapshot(root)
                (root / 'task_agent.py').write_text('candidate')
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text('forbidden')
                result = enforce(root, initial, {'task_agent.py'})
                self.assertFalse(result['accepted'])
                self.assertEqual(snapshot(root), initial)

    def test_textbook_meta_and_runtime_changes_are_rolled_back(self):
        self.assertTrue(editable('task_agent.py', 'I_textbook'))
        for name in ('meta_agent.py', 'utils/common.py', 'agent/tools/bash.py'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / 'task_agent.py').write_text('initial')
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text('original')
                initial = snapshot(root)
                dest.write_text('forbidden')
                (root / 'task_agent.py').write_text('candidate')
                self.assertFalse(editable(name, 'I_textbook'))
                self.assertFalse(enforce(root, initial, {'task_agent.py'})['accepted'])
                self.assertEqual(snapshot(root), initial)
