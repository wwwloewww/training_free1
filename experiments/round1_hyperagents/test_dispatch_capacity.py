from pathlib import Path
import tempfile
import unittest
from infra.proxy.service import Proxy
from infra.proxy.rpc_coordinator import dispatch_capacity


class CapacityTests(unittest.TestCase):
    def test_verified_model_bound_does_not_rewrite_historical_reservations(self):
        with tempfile.TemporaryDirectory() as directory:
            proxy=Proxy('http://unused.invalid','fixture',root=Path(directory),model_map={'solver':'glm-5'},
                        model_policy={'glm-5':{'reservation_tokens':1200000}})
            for _ in range(5):proxy.ledger.reserve(2000000,{'run_id':'historical'})
            self.assertEqual(proxy.reservation_upper_bound,1200000)
            self.assertEqual(dispatch_capacity(proxy,32),32)
            proxy.provider=lambda body:{'model':'glm-5','choices':[{'finish_reason':'stop','message':{'content':'fixture'}}],
                'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15}}
            proxy.dispatch({'model':'solver','messages':[{'role':'user','content':'fixture'}]},'solver_task','fixture')
            rows=proxy.ledger.export()
            self.assertEqual([r['reserved'] for r in rows[:5]],[2000000]*5)
            self.assertEqual(rows[-1]['reserved'],1200000)
            self.assertEqual(rows[-1]['used'],15)
    def test_active_calls_and_historical_unknowns_remain_fully_funded(self):
        with tempfile.TemporaryDirectory() as directory:
            proxy = Proxy('http://unused.invalid','fixture',root=Path(directory))
            for _ in range(5):
                proxy.ledger.reserve(2000000, {'run_id':'historical'})
            self.assertEqual(dispatch_capacity(proxy,16),16)
            for _ in range(8):
                rid=proxy.ledger.reserve(2000000, {'run_id':'active'})
                proxy.active_reservations.add(rid)
            self.assertEqual(dispatch_capacity(proxy,16),16)
            # Four failed calls become conservative permanent reservations.
            for rid in list(proxy.active_reservations)[:4]:
                proxy.active_reservations.remove(rid)
            self.assertEqual(dispatch_capacity(proxy,16),15)
            self.assertEqual(sum(r['reserved'] for r in proxy.ledger.export()),26000000)
