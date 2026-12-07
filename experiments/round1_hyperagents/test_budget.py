import concurrent.futures
import tempfile
import unittest
from pathlib import Path
from infra.proxy.ledger import Ledger, BudgetExhausted


class BudgetTests(unittest.TestCase):
    def test_concurrent_exact_limit_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / 'ledger.sqlite')
            Ledger(path, 50000).db.close()
            def request(_):
                ledger = Ledger(path, 50000)
                try:
                    ledger.reserve(10000, {'role': 'solver_task'})
                    return True
                except BudgetExhausted:
                    return False
                finally:
                    ledger.db.close()
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                self.assertEqual(sum(pool.map(request, range(20))), 5)
            ledger = Ledger(path, 50000)
            with self.assertRaises(BudgetExhausted):
                ledger.reserve(1, {})
            self.assertEqual(len(ledger.export()), 5)

    def test_usage_reconciliation_and_unknown_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            ledger = Ledger(str(Path(d) / 'ledger.sqlite'), 50000)
            rid = ledger.reserve(40000, {'role': 'coach_meta'})
            with self.assertRaises(KeyError):
                ledger.settle(rid, {})
            with self.assertRaises(BudgetExhausted):
                ledger.reserve(10001, {})
            ledger.settle(rid, {'prompt_tokens': 1000, 'completion_tokens': 1000, 'total_tokens': 2000})
            ledger.reserve(48000, {})
            with self.assertRaises(BudgetExhausted):
                ledger.reserve(1, {})

    def test_budget_cannot_reset_on_resume(self):
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / 'ledger.sqlite')
            Ledger(path, 50000)
            with self.assertRaises(ValueError):
                Ledger(path, 50001)


if __name__ == '__main__':
    unittest.main()
