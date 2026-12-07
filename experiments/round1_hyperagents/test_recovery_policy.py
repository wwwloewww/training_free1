"""Recovery may restore missing transport results, never select better answers."""
import csv
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from experiments.round1_hyperagents.micro_driver import recover_baseline


class RecoveryPolicyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.out = self.root / 'output'
        self.out.mkdir()
        source = self.root / 'data/paper_review'
        source.mkdir(parents=True)
        with (source / 'source_val.csv').open('w', newline='') as file:
            writer = csv.DictWriter(file, fieldnames=['id'])
            writer.writeheader()
            writer.writerows({'id': str(i)} for i in range(50))
        cases = [{'alias': alias, 'domain': domain, 'status': 'complete',
                  'accuracy': .5, 'headroom_passed': True}
                 for alias in ('solver_qwen', 'solver_cross')
                 for domain in ('paper_review', 'imo_grading')]
        cases[0].update(status='infrastructure_incomplete', accuracy=None)
        (self.out / 'headroom.json').write_text(json.dumps({'cases': cases}))
        self.path = self.out / 'paper_review-solver_qwen/solver/predictions.json'
        self.path.parent.mkdir(parents=True)
        self.prior = [{'id': str(i), 'status': 'completed', 'prediction': 'preserve'}
                      for i in range(45)]
        self.called = []

    def context(self):
        def solve(rpc, alias, tag, items):
            self.assertLessEqual(len(items), 2)
            self.called.extend(item['id'] for item in items)
            return ({'exit_code': 0}, [{'id': item['id'], 'status': 'completed',
                                       'prediction': 'retry'} for item in items], None)
        formatter = SimpleNamespace(QUESTION_ID='id', format_input_dict=lambda row: row)
        return {'root': self.root, 'out': self.out,
                'rpc': SimpleNamespace(exhausted=threading.Event()),
                'formatter': lambda domain: formatter, 'solve': solve,
                'grade': lambda *args: {'overall_accuracy': .5, 'total_correct': 25, 'total': 50}}

    def test_completed_answers_are_never_resampled(self):
        self.path.write_text(json.dumps(self.prior))
        result = recover_baseline(self.context())
        self.assertEqual(self.called, ['45', '46', '47', '48', '49'])
        self.assertEqual(len(result), 4)
        merged = json.loads((self.out / 'recovered-paper_review-solver_qwen/solver/predictions.json').read_text())
        self.assertEqual(merged[:45], self.prior)
        self.assertEqual(json.loads(self.path.read_text()), self.prior)

    def test_model_runtime_error_is_not_resampled_or_scored(self):
        prior = self.prior + [
            {'id': '45', 'status': 'infrastructure_error', 'error_type': 'TypeError'},
            {'id': '46', 'status': 'infrastructure_error', 'error_type': 'InternalServerError'}]
        self.path.write_text(json.dumps(prior))
        context = self.context()
        context['grade'] = lambda *args: self.fail('Incomplete condition cannot be scored')
        result = recover_baseline(context)
        self.assertEqual(self.called, ['46', '47', '48', '49'])
        self.assertEqual(result[0]['n_completed'], 49)
        self.assertIsNone(result[0]['accuracy'])
        self.assertEqual(result[0]['nontransport_errors_not_retried'], {'45': 'TypeError'})
        self.assertEqual(json.loads(self.path.read_text()), prior)


if __name__ == '__main__':
    unittest.main()
